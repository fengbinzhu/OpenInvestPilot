"""Static checks on the editable lines. Never import a submitted module here."""

import ast
import io
import tokenize
from itertools import zip_longest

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
}
LOOKUPS = {"getattr", "hasattr"}


# Exact leaf paths only. In particular, never grant a whole submodule.
ALLOWED = {
    "numpy": frozenset(
        [
            "abs",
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
}


def imports(tree):
    names = {"np": "numpy", "pd": "pandas", "aq": "akquant", "math": "math"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                names[item.asname or item.name.split(".")[0]] = item.name
        if isinstance(node, ast.ImportFrom):
            for item in node.names:
                names[item.asname or item.name] = f"{node.module}.{item.name}"
    return names


def check_module(node, parents, module):
    # A module cannot escape via aliases, containers, call arguments or getattr.
    leaf = node
    parts = []
    while isinstance(parents.get(leaf), ast.Attribute):
        leaf = parents[leaf]
        parts.append(leaf.attr)
    if not isinstance(leaf.ctx, ast.Load) or ".".join(parts) not in ALLOWED.get(
        module, ()
    ):
        fail(node.lineno, "Module attribute outside numerical allowlist")


def fail(line, message):
    raise ValueError(f"Line {line}: {message}")


def parse(source):
    for line_no, line in enumerate(source.split("\n"), 1):
        if "\r" in line.removesuffix("\r"):
            fail(line_no, "Use LF or CRLF line endings")
    try:
        tree = ast.parse(source)
        compile(tree, "<strategy>", "exec")
        markers = []
        for t in tokenize.generate_tokens(io.StringIO(source).readline):
            if (
                t.type == tokenize.COMMENT
                and t.string.strip() in {"### EDIT START", "### EDIT END"}
                and not t.line[: t.start[1]].strip()
            ):
                markers.append((t.start[0], t.string.strip()))
    except (SyntaxError, tokenize.TokenError) as e:
        fail(getattr(e, "lineno", None) or 1, str(e))
    if not markers or len(markers) % 2:
        fail(
            markers[-1][0] if markers else 1,
            "Require paired ### EDIT START and ### EDIT END",
        )
    regions = []
    for (a, start), (b, end) in zip(markers[::2], markers[1::2]):
        if not start.endswith("START") or not end.endswith("END") or b <= a + 1:
            fail(a, "Invalid or empty EDIT region")
        regions.append([a + 1, b - 1])
    return tree, regions


def fixed(text, regions):
    # Split only on LF. Retain CR, BOM, indentation and the final newline.
    lines = text.split("\n")
    previous = 0
    for a, b in regions:
        for i in range(previous, a - 1):
            yield i + 1, lines[i]
        yield a, None
        previous = b
    for i in range(previous, len(lines)):
        yield i + 1, lines[i]


def validate_edit(original, proposed):
    before = original.removeprefix("\ufeff")
    source = proposed.removeprefix("\ufeff")
    tree, regions = parse(source)
    old = regions if proposed == original else parse(before)[1]
    for left, right in zip_longest(fixed(original, old), fixed(proposed, regions)):
        if not left or not right or left[1] != right[1]:
            fail((right or left)[0], "Read-only content outside EDIT changed")
    modules = imports(tree)
    parents = {child: n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if not any(a <= line <= b for a, b in regions):
            continue
        if isinstance(
            node,
            (
                ast.Import,
                ast.ImportFrom,
                ast.Global,
                ast.Nonlocal,
                ast.ClassDef,
                ast.Match,
            ),
        ):
            fail(line, f"{type(node).__name__} is forbidden in EDIT")
        if isinstance(node, ast.Attribute) and (
            node.attr.startswith("_") or node.attr in BLOCKED | LOOKUPS
        ):
            fail(line, f"Forbidden attribute {node.attr}")
        if not isinstance(node, ast.Name):
            continue
        name = node.id
        if name in modules:
            check_module(node, parents, modules[name])
        if name.startswith("__") or name in BLOCKED:
            fail(line, f"Forbidden name {name}")
        if name in LOOKUPS:
            call = parents[node]
            if (
                not isinstance(call, ast.Call)
                or call.func is not node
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
                    continue
            fail(
                attr.lineno,
                f"{name} requires one public string literal, no concatenation",
            )
    return tree, regions
