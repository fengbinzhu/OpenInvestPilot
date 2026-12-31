"""Static checks on a whole strategy file. Never import a submitted module here."""

import ast
import io
import tokenize

BLOCKED = {
    "setattr",
    "delattr",
    "vars",
    "dir",
    "globals",
    "locals",
    "open",
    "exec",
    "eval",
    "compile",
    "os",
    "sys",
    "subprocess",
    "socket",
    "builtins",
    "importlib",
    "pathlib",
    "shutil",
    "requests",
    "urllib",
    "pickle",
    "marshal",
    "ctypes",
    "input",
    "breakpoint",
    "memoryview",
    "help",
    "exit",
    "quit",
    "inspect",
    "io",
    "runpy",
    "threading",
    "multiprocessing",
    "load",
    "save",
    "loadtxt",
    "savetxt",
    "savez",
    "fromfile",
    "tofile",
    "memmap",
    "dump",
    "dumps",
    "loadlib",
    "format",
    "format_map",
    "attrgetter",
    "methodcaller",
    # Table and array methods that write files or reach a database.
    "to_clipboard",
    "to_csv",
    "to_excel",
    "to_feather",
    "to_hdf",
    "to_html",
    "to_json",
    "to_latex",
    "to_markdown",
    "to_orc",
    "to_parquet",
    "to_pickle",
    "to_sql",
    "to_stata",
    "to_string",
    "to_xml",
}
LOOKUPS = {"getattr", "hasattr"}


# Exact leaf paths only. In particular, never grant a whole submodule.
ALLOWED = {
    "numpy": frozenset(
        [
            "abs",
            "isfinite",
            "linalg.solve",
            "vstack",
            "full",
            "asarray",
            "float64",
            "errstate",
            "diag",
            "any",
            "all",
            "eye",
            "flatnonzero",
            "arange",
            "argsort",
            "array",
            "clip",
            "corrcoef",
            "cov",
            "diff",
            "divide",
            "exp",
            "isnan",
            "log",
            "log1p",
            "max",
            "maximum",
            "mean",
            "median",
            "min",
            "nan",
            "ndarray",
            "nanmax",
            "nanmean",
            "nanmedian",
            "nanmin",
            "nanstd",
            "nansum",
            "nanvar",
            "ones",
            "ones_like",
            "polyfit",
            "sqrt",
            "std",
            "sum",
            "var",
            "where",
            "zeros",
            "zeros_like",
        ]
    ),
    "pandas": {"DataFrame", "Series", "concat"},
    "math": {"sqrt", "log", "log1p", "exp", "isfinite", "isnan", "pi", "e", "nan"},
    "aqtrader": {
        "Strategy",
        "FactorSpec",
        "combine_rank",
        "combine_zscore",
        "combine_weighted",
    },
    "__future__": {"annotations"},
    "typing": {
        "Any",
        "Dict",
        "Iterable",
        "List",
        "Optional",
        "Sequence",
        "Set",
        "Tuple",
        "Union",
    },
}


def fail(line, message):
    raise ValueError(f"Line {line}: {message}")


def parse(source):
    for line_no, line in enumerate(source.split("\n"), 1):
        if "\r" in line.removesuffix("\r"):
            fail(line_no, "Use LF or CRLF line endings")
    try:
        tree = ast.parse(source)
        compile(tree, "<strategy>", "exec")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        fail(getattr(e, "lineno", None) or 1, getattr(e, "msg", None) or str(e))
    return tree


def imports(tree):
    """Map each imported name to its module, or to None for an allowed member."""
    names = {"np": "numpy", "pd": "pandas", "aq": "aqtrader", "math": "math"}
    seen = set()
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        member = isinstance(node, ast.ImportFrom)
        for item in node.names:
            module = node.module if member else item.name
            if (member and node.level) or module not in ALLOWED:
                fail(node.lineno, f"Import of {module or '.'} is not allowed")
            if member and item.name not in ALLOWED[module]:
                fail(node.lineno, f"Import of {module}.{item.name} is not allowed")
            name = item.asname or item.name
            # Checks are by name, so one name must never stand for two things.
            if name in seen:
                fail(node.lineno, f"{name} is imported twice")
            seen.add(name)
            names[name] = None if member else module
    return names


def check_module(node, parents, module):
    # A module cannot escape via aliases, containers, call arguments or getattr.
    leaf = node
    parts = []
    while isinstance(parents.get(leaf), ast.Attribute):
        leaf = parents[leaf]
        parts.append(leaf.attr)
    allowed = {""} if module is None else ALLOWED.get(module, ())
    if not isinstance(leaf.ctx, ast.Load) or ".".join(parts) not in allowed:
        fail(node.lineno, "Module attribute outside numerical allowlist")


def check_layout(tree):
    """Imports, constants, helper functions and one strategy class, nothing else."""
    strategy = None
    for i, node in enumerate(tree.body):
        if isinstance(node, ast.ClassDef):
            if strategy:
                fail(node.lineno, "Only one class is allowed")
            strategy = node
        elif not isinstance(
            node,
            (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.Assign, ast.AnnAssign),
        ) and not (
            i == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
        ):
            fail(node.lineno, "Move this statement into a function or the class")
    bases = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "aqtrader":
            bases.update(
                item.asname or item.name
                for item in node.names
                if item.name == "Strategy"
            )
        if isinstance(node, ast.Import):
            bases.update(
                (item.asname or item.name) + ".Strategy"
                for item in node.names
                if item.name == "aqtrader"
            )
    if (
        not strategy
        or [ast.unparse(b) in bases for b in strategy.bases] != [True]
        or strategy.keywords
    ):
        fail(
            strategy.lineno if strategy else 1,
            "One class must inherit aqtrader.Strategy",
        )
    methods = {n.name: n for n in strategy.body if isinstance(n, ast.FunctionDef)}
    signatures = {"on_rebalance": 2, "on_cross_section": 3, "on_bars": 4, "on_bar": 2}
    callbacks = [methods[k] for k in signatures if k in methods]
    if not callbacks:
        fail(
            strategy.lineno,
            "Implement on_bar, on_bars, on_rebalance or on_cross_section",
        )
    for callback in callbacks:
        args = callback.args
        if (
            len(args.args + args.posonlyargs) != signatures[callback.name]
            or args.vararg
            or args.kwarg
            or args.kwonlyargs
            or callback.decorator_list
        ):
            fail(callback.lineno, f"Invalid signature for {callback.name}")
    return strategy, callbacks[0]


def check_lookup(call, name, line, source):
    if (
        not isinstance(call, ast.Call)
        or not isinstance(call.func, ast.Name)
        or call.func.id != name
        or call.keywords
        or len(call.args) not in ((2, 3) if name == "getattr" else (2,))
        or any(isinstance(x, ast.Starred) for x in call.args)
    ):
        fail(line, f"{name} requires direct positional arguments")
    attr = call.args[1]
    if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
        tokens = tokenize.generate_tokens(
            io.StringIO(ast.get_source_segment(source, attr)).readline
        )
        if (
            sum(t.type == tokenize.STRING for t in tokens) == 1
            and not attr.value.startswith("_")
            and attr.value not in BLOCKED | LOOKUPS
        ):
            return
    fail(attr.lineno, f"{name} requires one public string literal, no concatenation")


def check_code(text, *, market="AShare"):
    """Return the strategy kind and the line of its callback."""
    source = text.removeprefix("\ufeff")
    tree = parse(source)
    modules = imports(tree)
    strategy, callback = check_layout(tree)
    parents = {child: n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}

    def on_self(node):
        return isinstance(node.value, ast.Name) and node.value.id == "self"

    # Private fields are readable only when this file sets them itself.
    own = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.ctx, ast.Store)
        and on_self(node)
        and not node.attr.startswith("__")
    } | {n.name for n in strategy.body if isinstance(n, ast.FunctionDef)}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if (
            isinstance(node, (ast.Global, ast.Nonlocal, ast.Match))
            or isinstance(node, (ast.Import, ast.ImportFrom, ast.ClassDef))
            and parents[node] is not tree
        ):
            fail(line, f"{type(node).__name__} is not allowed here")
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("__")
            and node.name != "__init__"
        ):
            fail(line, f"Forbidden name {node.name}")
        if isinstance(node, ast.Attribute):
            if (
                node.attr == "__init__"
                and ast.unparse(node) == "super().__init__"
                and isinstance(parents[node], ast.Call)
                and parents[node].func is node
            ):
                continue
            private = node.attr.startswith("_") and not (
                on_self(node) and node.attr in own and not node.attr.startswith("__")
            )
            if private or node.attr in BLOCKED | LOOKUPS:
                fail(line, f"Forbidden attribute {node.attr}")
        if not isinstance(node, ast.Name):
            continue
        name = node.id
        if name in modules:
            check_module(node, parents, modules[name])
        if name.startswith("__") or name in BLOCKED:
            fail(line, f"Forbidden name {name}")
        if name in LOOKUPS:
            check_lookup(parents[node], name, line, source)
    from oip.expressions import validate_access

    validate_access(tree, strategy, parents, source, market)
    kind = "cross" if callback.name != "on_bar" else "time"
    return kind, callback.lineno
