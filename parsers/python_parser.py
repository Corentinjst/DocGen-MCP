"""Python file parser via the standard ``ast`` module.

Extracts from a ``.py`` file the structural elements useful for
documentation generation:

* imports (used modules),
* functions and classes defined at module level,
* significant global variables,
* pandas ``pd.read_*`` calls (source tables / files)
  and ``df.to_*`` calls (produced tables / files).

The parser does not raise exceptions on an invalid file: it returns
a ``ParsedFile`` with ``parse_errors`` populated, in line with the rule
in CLAUDE.md (error handling, line 90).
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
# Data structures
# ─────────────────────────────────────────────────────────────


@dataclass
class ParsedFunction:
    """Represents a function defined at module level."""

    name: str
    arguments: list[str]
    docstring: str | None = None


@dataclass
class ParsedClass:
    """Represents a class defined at module level."""

    name: str
    methods: list[ParsedFunction]
    docstring: str | None = None


@dataclass
class ParsedVariable:
    """Represents a global variable (module-level assignment)."""

    name: str
    value: str | None = None  # simple literal as str, None otherwise


@dataclass
class ParsedFile:
    """Structured result of parsing a Python file.

    This structure is consumed by ``generators/prompt_builder.py`` to
    build the prompt sent to the LLM.
    """

    file_name: str
    imports: list[str] = field(default_factory=list)
    functions: list[ParsedFunction] = field(default_factory=list)
    classes: list[ParsedClass] = field(default_factory=list)
    global_variables: list[ParsedVariable] = field(default_factory=list)
    data_inputs: list[str] = field(default_factory=list)
    data_outputs: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────
# Sentinel for call arguments not statically resolvable
# ─────────────────────────────────────────────────────────────

DYNAMIC_VALUE = "<dynamic>"

# Pandas methods treated as sources / outputs.
# Detection is done by prefix of the attribute name.
_INPUT_METHOD_PREFIX = "read_"
_OUTPUT_METHOD_PREFIX = "to_"

# ``to_*`` methods that should NOT be treated as data outputs
# (present on many non-DataFrame objects or harmless).
_OUTPUT_METHOD_BLACKLIST = {
    "to_string",
    "to_dict",
    "to_list",
    "to_numpy",
    "to_records",
    "to_bytes",
    "to_pydatetime",
    "to_period",
    "to_timestamp",
}


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────


def parse_python_file(path: str | Path) -> ParsedFile:
    """Parses a Python file from its path on disk.

    Args:
        path: Path to the ``.py`` file to analyse.

    Returns:
        A ``ParsedFile`` whose ``parse_errors`` is non-empty on read
        or syntax errors.
    """
    path = Path(path)
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Lecture impossible de %s : %s", path, exc)
        return ParsedFile(
            file_name=path.name,
            parse_errors=[f"Lecture impossible : {exc}"],
        )
    return parse_python_source(source, file_name=path.name)


def parse_python_source(source: str, file_name: str = "<string>") -> ParsedFile:
    """Parses a Python file from its source code.

    Allows testing the parser without I/O.

    Args:
        source: Python source code.
        file_name: File name to report in the result
            (purely informational).

    Returns:
        A complete ``ParsedFile``.
    """
    parsed = ParsedFile(file_name=file_name)

    try:
        tree = ast.parse(source, filename=file_name)
    except SyntaxError as exc:
        msg = (
            f"Erreur de syntaxe ligne {exc.lineno} : "
            f"{exc.msg or 'syntaxe Python invalide'}"
        )
        logger.warning("Parse échoué pour %s : %s", file_name, msg)
        parsed.parse_errors.append(msg)
        return parsed

    parsed.imports = _extract_imports(tree)
    parsed.functions = _extract_module_functions(tree)
    parsed.classes = _extract_module_classes(tree)
    parsed.global_variables = _extract_global_variables(tree)
    parsed.data_inputs, parsed.data_outputs = _extract_pandas_io(tree)

    return parsed


# ─────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────


def _extract_imports(tree: ast.Module) -> list[str]:
    """Returns the list of imported modules (deduplicated, stable order)."""
    imports: list[str] = []
    seen: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in seen:
                    seen.add(alias.name)
                    imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module and module not in seen:
                seen.add(module)
                imports.append(module)
    return imports


def _extract_module_functions(tree: ast.Module) -> list[ParsedFunction]:
    """Returns functions defined directly at module level."""
    return [
        _build_parsed_function(node)
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _extract_module_classes(tree: ast.Module) -> list[ParsedClass]:
    """Returns classes defined directly at module level."""
    classes: list[ParsedClass] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [
                _build_parsed_function(child)
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            classes.append(
                ParsedClass(
                    name=node.name,
                    methods=methods,
                    docstring=ast.get_docstring(node),
                )
            )
    return classes


def _build_parsed_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> ParsedFunction:
    """Builds a ``ParsedFunction`` from an AST node."""
    args: list[str] = []
    for arg in node.args.args:
        if arg.annotation is not None:
            args.append(f"{arg.arg}: {ast.unparse(arg.annotation)}")
        else:
            args.append(arg.arg)
    return ParsedFunction(
        name=node.name,
        arguments=args,
        docstring=ast.get_docstring(node),
    )


def _extract_global_variables(tree: ast.Module) -> list[ParsedVariable]:
    """Returns global variables (simple top-level assignments).

    Filters out private names (prefixed with ``_``).
    """
    variables: list[ParsedVariable] = []
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id.startswith("_"):
                continue
            variables.append(
                ParsedVariable(
                    name=target.id,
                    value=_literal_or_none(node.value),
                )
            )
    return variables


def _extract_pandas_io(tree: ast.Module) -> tuple[list[str], list[str]]:
    """Detects pandas ``pd.read_*`` and ``*.to_*`` calls.

    Returns two lists: sources and outputs. If the first argument
    of the call is a literal, its value is kept; otherwise
    ``<dynamic>`` is used to signal a statically unresolvable reference.
    """
    inputs: list[str] = []
    outputs: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue

        method = func.attr
        first_arg = _literal_or_none(node.args[0]) if node.args else None
        label = first_arg if first_arg is not None else DYNAMIC_VALUE

        # Input: pd.read_* / pandas.read_* (receiver must be `pd`/`pandas`).
        if method.startswith(_INPUT_METHOD_PREFIX) and _is_pandas_receiver(func.value):
            inputs.append(f"{method}: {label}")

        # Output: <something>.to_<format>(...).
        elif method.startswith(_OUTPUT_METHOD_PREFIX) and method not in _OUTPUT_METHOD_BLACKLIST:
            outputs.append(f"{method}: {label}")

    return inputs, outputs


def _is_pandas_receiver(node: ast.expr) -> bool:
    """True if ``node`` represents ``pd`` or ``pandas`` (Name)."""
    return isinstance(node, ast.Name) and node.id in {"pd", "pandas"}


def _literal_or_none(node: ast.expr) -> str | None:
    """Returns the str representation of a simple literal, or None.

    Used for:
      - global variable values,
      - first argument of a pandas call.
    """
    if isinstance(node, ast.Constant):
        # str, int, float, bool, None
        return repr(node.value) if isinstance(node.value, str) else str(node.value)
    return None
