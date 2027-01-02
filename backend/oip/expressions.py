"""The only factor inputs accepted from the editor are literal, parsed expressions."""

import ast
import io
import math
import tokenize

from oip.data.feeds import registry

# Deliberately smaller than the Python namespace used by the engine.
OPERATORS = frozenset(
    [
        "abs",
        "sign",
        "exp",
        "maximum",
        "minimum",
        "clip",
        "log",
        "log1p",
        "sqrt",
        "signed_power",
        "inverse",
        "div",
        "where",
        "delay",
        "delta",
        "ts_returns",
        "ts_sum",
        "ts_mean",
        "ts_var",
        "ts_std",
        "ts_zscore",
        "ts_av_diff",
        "ts_min",
        "ts_max",
        "ts_argmin",
        "ts_argmax",
        "ts_scale",
        "ts_decay_linear",
        "ts_trend",
        "ts_skew",
        "ts_kurt",
        "ts_rank",
        "ts_median",
        "ts_mad",
        "ts_ewma",
        "ts_product",
        "ts_cov",
        "ts_corr",
        "ts_beta",
        "ts_resid",
        "ts_ir",
        "rank",
        "demean",
        "zscore",
        "scale",
        "winsorize",
        "winsorize_mad",
        "regression_neut",
        "ols_neut",
        "group_mean",
        "group_max",
        "group_min",
        "group_demean",
        "group_zscore",
        "group_rank",
        "Abs",
        "Sign",
        "Log",
        "Log1p",
        "Sqrt",
        "SignedPower",
        "Max2",
        "Min2",
        "If",
        "Delay",
        "Delta",
        "Ts_Sum",
        "Ts_Mean",
        "Ts_Std",
        "Ts_Min",
        "Ts_Max",
        "Ts_Rank",
        "Ts_ZScore",
        "Ts_DecayLinear",
        "Ts_Corr",
        "Ts_Skew",
        "Ts_Kurt",
        "Ts_MAD",
        "Ts_Trend",
        "EWMA",
        "Rank",
        "ZScore",
        "Demean",
        "Neut",
        "GroupDemean",
        "GroupZScore",
        "GroupRank",
    ]
)
PROTECTED = {
    "factors",
    "required_fields",
    "get_field",
    "get_causal_history",
    "set_cursor",
    "FactorSpec",
    "source",
    "expr",
    "expression_text",
    "resolve_factor_path",
}
INTERNAL = {
    "_engine",
    "_data_view",
    "_factor_bridge",
    "_schedule",
    "_all_dates",
    "_tranche_book",
    "_current_date",
    "_current_ts",
    "_configure_runtime",
    "_bind_engine",
    "_current_cache_date_idx",
    "_current_universe",
    "_date_to_idx",
}


def validate_expression(text, fields):
    invalid = ValueError(
        "Use registered fields, numeric constants and factor operations only"
    )
    if (
        type(text) is not str
        or not 1 <= len(text) <= 4096
        or not text.isascii()
        or any(s in text for s in ("#", "\\", "\n", "\r", "//"))
    ):
        raise invalid
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except (ValueError, SyntaxError, RecursionError):
        raise invalid from None
    if sum(1 for _ in ast.walk(tree)) > 512:
        raise invalid

    def visit(node, depth=0):
        if depth > 48:
            raise invalid
        if (
            isinstance(node, ast.Name)
            and node.id in fields
            and node.id not in OPERATORS
        ):
            return
        if (
            isinstance(node, ast.Constant)
            and type(node.value) in (int, float)
            and abs(node.value) <= 1e12
            and math.isfinite(node.value)
        ):
            return
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in OPERATORS
            and not node.keywords
            and node.args
        ):
            for index, child in enumerate(node.args):
                if (
                    node.func.id == "ols_neut"
                    and index == 1
                    and isinstance(child, ast.List)
                ):
                    for entry in child.elts:
                        visit(entry, depth + 1)
                else:
                    visit(child, depth + 1)
            return
        if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow)
        ):
            if isinstance(node.op, ast.Pow) and not (
                isinstance(node.right, ast.Constant)
                and type(node.right.value) in (int, float)
                and 0 <= node.right.value <= 16
            ):
                raise invalid
            visit(node.left, depth + 1)
            visit(node.right, depth + 1)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            visit(node.operand, depth + 1)
            return
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(
                node.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)
            )
        ):
            visit(node.left, depth + 1)
            visit(node.comparators[0], depth + 1)
            return
        raise invalid

    visit(tree.body)


def literal(node, source):
    if isinstance(node, ast.Constant) and type(node.value) is str:
        segment = ast.get_source_segment(source, node)
        tokens = tokenize.generate_tokens(io.StringIO(segment).readline)
        if sum(t.type == tokenize.STRING for t in tokens) == 1:
            return node.value
    raise ValueError("Use a single string literal")


def validate_access(tree, strategy, parents, source, market):
    """Check bindings as well as calls. A constructor must not escape as a value."""
    constructors, modules = set(), set()
    for n in tree.body:
        if isinstance(n, ast.ImportFrom) and n.module == "aqtrader":
            constructors.update(
                a.asname or a.name for a in n.names if a.name == "FactorSpec"
            )
        if isinstance(n, ast.Import):
            modules.update(a.asname or a.name for a in n.names if a.name == "aqtrader")
    fields = None
    permitted = set()

    def available():
        nonlocal fields
        if fields is None:
            fields = registry(market)
        return fields

    def field(arg):
        if literal(arg, source) not in available():
            raise ValueError("Unknown market field")

    def constructor(node):
        return (isinstance(node, ast.Name) and node.id in constructors) or (
            isinstance(node, ast.Attribute)
            and node.attr == "FactorSpec"
            and isinstance(node.value, ast.Name)
            and node.value.id in modules
        )

    def factor(call):
        if not isinstance(call, ast.Call) or not constructor(call.func) or call.args:
            raise ValueError("Declare factors using FactorSpec(expr=...) only")
        args = {kw.arg: kw.value for kw in call.keywords}
        if "expr" not in args or set(args) - {"expr", "name", "weight", "sign"}:
            raise ValueError("Only a literal FactorSpec expr is supported")
        validate_expression(literal(args["expr"], source), available())
        if "name" in args:
            name = literal(args["name"], source)
            if "/" in name or "\\" in name or ".." in name:
                raise ValueError("Invalid factor label")
        for k in {"weight", "sign"} & args.keys():
            value = ast.literal_eval(args[k])
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("Expected finite numeric factor weight")
        permitted.add(call.func)

    try:
        for n in strategy.body:
            if not isinstance(n, (ast.Assign, ast.AnnAssign)):
                continue
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for target in targets:
                if not isinstance(target, ast.Name) or target.id not in (
                    "required_fields",
                    "factors",
                ):
                    continue
                if len(targets) != 1 or not isinstance(n.value, ast.Tuple):
                    raise ValueError(
                        "Use a literal tuple for factors and required_fields"
                    )
                for arg in n.value.elts:
                    if target.id == "factors":
                        factor(arg)
                    else:
                        field(arg)
                permitted.add(target)
        for n in ast.walk(tree):
            if n in permitted:
                continue
            if isinstance(n, ast.alias) and n.asname in (
                PROTECTED | INTERNAL | {"__builtins__"}
            ):
                raise ValueError("Invalid import alias")
            if isinstance(n, ast.Name) and n.id in INTERNAL:
                raise ValueError("Cannot replace engine hooks")
            if constructor(n):
                raise ValueError("Use FactorSpec directly inside the factors tuple")
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if n.name in PROTECTED | INTERNAL or n.name.startswith("_dispatch_"):
                    raise ValueError("Cannot replace engine hooks")
                if n.decorator_list and any(
                    not isinstance(d, ast.Name)
                    or d.id not in ("staticmethod", "classmethod")
                    for d in n.decorator_list
                ):
                    raise ValueError("Unsupported decorator")
            if isinstance(n, ast.Name) and n.id in {
                "factors",
                "required_fields",
                "FactorSpec",
            }:
                raise ValueError("Use a class-level declaration only")
            if isinstance(n, ast.keyword) and n.arg in {"factors", "required_fields"}:
                raise ValueError("Cannot override field or factor declarations")
            if isinstance(n, ast.Attribute):
                if n.attr in INTERNAL or n.attr.startswith("_dispatch_"):
                    raise ValueError("Forbidden attribute")
                if n.attr in PROTECTED - {"get_field"}:
                    raise ValueError("Dynamic factor and data access is not allowed")
                if n.attr == "get_field":
                    call = parents[n]
                    if not (
                        isinstance(n.value, ast.Name)
                        and n.value.id == "self"
                        and isinstance(call, ast.Call)
                        and call.func is n
                        and len(call.args) <= 1
                        and all(
                            k.arg in {"field", "lookback", "symbols"}
                            for k in call.keywords
                        )
                    ):
                        raise ValueError("Use self.get_field with a field literal")
                    args = call.args + [
                        k.value for k in call.keywords if k.arg == "field"
                    ]
                    if len(args) != 1:
                        raise ValueError("Expected one field")
                    field(args[0])
            if isinstance(n, ast.keyword) and n.arg == "group_field":
                field(n.value)
            if isinstance(n, ast.Call):
                if (
                    isinstance(n.func, ast.Name)
                    and n.func.id in ("getattr", "hasattr")
                    and len(n.args) > 1
                ):
                    attr = n.args[1]
                    if isinstance(attr, ast.Constant) and attr.value in PROTECTED:
                        raise ValueError("Dynamic field access is not allowed")
                if any(kw.arg is None for kw in n.keywords):
                    raise ValueError("Keyword expansion is not allowed")
                if (
                    isinstance(n.func, ast.Attribute)
                    and n.func.attr == "__init__"
                    and (n.args or n.keywords)
                ):
                    raise ValueError("Use super().__init__() without overrides")
    except (ValueError, TypeError, OverflowError) as exc:
        msg = (
            str(exc)
            if isinstance(exc, ValueError) and not str(exc).startswith("malformed")
            else "Invalid declaration"
        )
        raise ValueError(f"Line {getattr(n, 'lineno', 1)}: {msg}") from None


def validate_runtime(strategy, market):
    """Check the actual instance immediately before aqtrader reads its dependencies."""
    from aqtrader import FactorSpec

    specs, required = strategy.factors, strategy.required_fields
    if type(specs) is not tuple or type(required) is not tuple:
        raise ValueError("Invalid strategy dependencies")
    if specs or required:
        fields = registry(market)
        if any(type(f) is not str or f not in fields for f in required):
            raise ValueError("Unknown market field")
        for spec in specs:
            if (
                type(spec) is not FactorSpec
                or spec.source is not None
                or type(spec.expr) is not str
            ):
                raise ValueError("Invalid factor declaration")
            validate_expression(spec.expr, fields)
