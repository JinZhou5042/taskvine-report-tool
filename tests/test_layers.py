"""Each layer of the program imports only from itself and from the layers below it."""

import ast
import pathlib

PACKAGE = pathlib.Path(__file__).resolve().parents[1] / "taskvine_report"
# From the bottom to the top, the first part of the name of each module
LAYERS = [
    {
        "__init__",
        "arrays",
        "cache",
        "colours",
        "compiled",
        "failures",
        "formatting",
        "grouped_rows",
        "memory",
        "pool",
        "stages",
        "threads",
    },
    {"grammar"},
    {"facts"},
    {"lists"},
    {"metrics"},
    {"insights"},
    {"first_answers"},
    {"parse"},
    {"store"},
    {"cli", "compare", "export", "figures", "old_options", "server", "summary", "terminal"},
]


def modules():
    """The file of each module by its name inside of the package."""
    out = {}
    for path in PACKAGE.rglob("*.py"):
        parts = path.relative_to(PACKAGE).with_suffix("").parts
        out[".".join(parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts)] = path
    return out


def imports(name, path, known):
    """The modules of the package that a module imports, also inside of a function."""
    package = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
    package = [] if name == "__init__" else package
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("taskvine_report"):
                    yield alias.name.partition(".")[2] or "__init__"
        elif isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith("taskvine_report")):
            base = package[: len(package) + 1 - node.level] if node.level else []
            module = node.module or ""
            base = [*base, *(module if node.level else module.partition(".")[2]).split(".")]
            for alias in node.names:  # what is imported is a module, or it stands in one
                whole = ".".join(part for part in [*base, alias.name] if part)
                yield whole if whole in known else ".".join(filter(None, base)) or "__init__"


def layer(module):
    return next(n for n, names in enumerate(LAYERS) if module.split(".")[0] in names)


def test_every_module_has_a_layer():
    names = {name.split(".")[0] for name in modules()}
    assert names == set().union(*LAYERS), "a new module needs a place in LAYERS"


def test_no_layer_imports_one_above_it():
    known = modules()
    up = {
        (name, other)
        for name, path in known.items()
        for other in imports(name, path, known)
        if layer(other) > layer(name)
    }
    assert up == set(), "a layer imports only from the layers below it, see docs/develop.md"
