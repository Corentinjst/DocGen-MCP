"""SQL file and dbt model parser via ``sqlglot``.

Extracts from a ``.sql`` file (standard SQL or dbt model):

* source tables (FROM / JOIN / ``ref()`` / ``source()``),
* produced tables (CREATE / INSERT targets, or the file name
  for dbt models),
* selected columns (with alias and raw expression),
* ``WHERE`` / ``HAVING`` filters,
* aggregation functions used,
* CTEs.

As with ``python_parser.py``, the parser never raises exceptions on
an invalid file: it returns a ``ParsedSQLFile`` with ``parse_errors``
populated (cf. CLAUDE.md line 90).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
# Data structures
# ─────────────────────────────────────────────────────────────


@dataclass
class ParsedColumn:
    """Column from a SELECT clause."""

    name: str         # alias if present, otherwise raw expression
    expression: str   # original SQL expression (e.g. "SUM(montant)")


@dataclass
class ParsedCTE:
    """Common Table Expression (``WITH`` clause)."""

    name: str
    role: str | None = None  # optional comment above the definition


@dataclass
class ParsedSQLFile:
    """Structured result of parsing a SQL file or dbt model.

    Consumed by ``generators/prompt_builder.py``.
    """

    file_name: str
    dialect: str | None = None
    is_dbt: bool = False
    source_tables: list[str] = field(default_factory=list)
    output_tables: list[str] = field(default_factory=list)
    columns: list[ParsedColumn] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    aggregations: list[str] = field(default_factory=list)
    ctes: list[ParsedCTE] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────
# dbt pre-processing (deterministic regex, before sqlglot)
# ─────────────────────────────────────────────────────────────


_RE_REF = re.compile(r"""\{\{\s*ref\s*\(\s*['"]([^'"]+)['"]\s*\)\s*\}\}""")
_RE_SOURCE = re.compile(
    r"""\{\{\s*source\s*\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*\)\s*\}\}"""
)
_RE_CONFIG = re.compile(r"""\{\{\s*config\s*\([^}]*\)\s*\}\}""", re.DOTALL)


def _preprocess_dbt(sql: str) -> tuple[str, bool]:
    """Substitutes common dbt Jinja directives with their SQL equivalent.

    - ``{{ ref('foo') }}`` → ``foo``
    - ``{{ source('schema', 'table') }}`` → ``schema.table``
    - ``{{ config(...) }}`` → removed

    Returns the pre-processed SQL and a boolean ``is_dbt`` set to True if
    at least one substitution occurred.
    """
    is_dbt = False

    def _sub_ref(match: re.Match[str]) -> str:
        nonlocal is_dbt
        is_dbt = True
        return match.group(1)

    def _sub_source(match: re.Match[str]) -> str:
        nonlocal is_dbt
        is_dbt = True
        return f"{match.group(1)}.{match.group(2)}"

    def _sub_config(match: re.Match[str]) -> str:
        nonlocal is_dbt
        is_dbt = True
        return ""

    sql = _RE_REF.sub(_sub_ref, sql)
    sql = _RE_SOURCE.sub(_sub_source, sql)
    sql = _RE_CONFIG.sub(_sub_config, sql)
    return sql, is_dbt


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────


def parse_sql_file(path: str | Path) -> ParsedSQLFile:
    """Parses a SQL file from its path on disk."""
    path = Path(path)
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Lecture impossible de %s : %s", path, exc)
        return ParsedSQLFile(
            file_name=path.name,
            parse_errors=[f"Lecture impossible : {exc}"],
        )
    return parse_sql_source(source, file_name=path.name)


def parse_sql_source(sql: str, file_name: str = "<string>") -> ParsedSQLFile:
    """Parses a SQL file from its source code.

    Applies dbt pre-processing then delegates to ``sqlglot``. Any
    parsing error is captured in ``parse_errors``.
    """
    parsed = ParsedSQLFile(file_name=file_name)

    preprocessed, is_dbt = _preprocess_dbt(sql)
    parsed.is_dbt = is_dbt

    try:
        tree = sqlglot.parse_one(preprocessed)
    except SqlglotError as exc:
        msg = f"Parsing SQL impossible : {exc}"
        logger.warning("Parse SQL échoué pour %s : %s", file_name, msg)
        parsed.parse_errors.append(msg)
        return parsed
    except Exception as exc:  # noqa: BLE001 — tolerance for sqlglot
        msg = f"Erreur inattendue lors du parsing SQL : {exc}"
        logger.warning("Parse SQL échoué pour %s : %s", file_name, msg)
        parsed.parse_errors.append(msg)
        return parsed

    if tree is None:
        parsed.parse_errors.append("Parsing SQL impossible : aucun arbre produit.")
        return parsed

    # CTEs (always collected first — used to filter sources).
    parsed.ctes = _extract_ctes(tree, original_sql=sql)
    cte_names = {c.name for c in parsed.ctes}

    # Produced tables (CREATE / INSERT) + dbt fallback.
    parsed.output_tables = _extract_output_tables(tree)
    if parsed.is_dbt and not parsed.output_tables:
        parsed.output_tables = [Path(file_name).stem]

    # Source tables: all tables except CTEs and target tables.
    excluded = cte_names | set(parsed.output_tables)
    parsed.source_tables = _extract_source_tables(tree, excluded=excluded)

    # Columns: look at the main (outermost) SELECT.
    main_select = _find_main_select(tree)
    if main_select is not None:
        parsed.columns = _extract_columns(main_select)

    # Filters: all WHERE and HAVING encountered (including inside CTEs).
    parsed.filters = _extract_filters(tree)

    # Aggregations: deduplicated by type.
    parsed.aggregations = _extract_aggregations(tree)

    return parsed


# ─────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────


def _extract_output_tables(tree: exp.Expression) -> list[str]:
    """Returns the target table(s) of a CREATE or INSERT statement."""
    outputs: list[str] = []
    if isinstance(tree, exp.Create) and isinstance(tree.this, exp.Expression):
        target = _table_name(tree.this)
        if target:
            outputs.append(target)
    elif isinstance(tree, exp.Insert) and isinstance(tree.this, exp.Expression):
        target = _table_name(tree.this)
        if target:
            outputs.append(target)
    return outputs


def _extract_source_tables(
    tree: exp.Expression, excluded: set[str]
) -> list[str]:
    """Returns tables referenced (FROM/JOIN) excluding CTEs and targets.

    Preserves appearance order and deduplicates.
    """
    sources: list[str] = []
    seen: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = _table_name(table)
        if not name or name in excluded or name in seen:
            continue
        seen.add(name)
        sources.append(name)
    return sources


def _table_name(node: exp.Expression) -> str:
    """Returns ``schema.table`` or ``table`` depending on what is available."""
    if isinstance(node, exp.Table):
        db = node.args.get("db")
        if db is not None:
            return f"{db.name}.{node.name}"
        return node.name
    # For CREATE/INSERT targets that may be wrapped.
    return node.sql()


def _find_main_select(tree: exp.Expression) -> exp.Select | None:
    """Returns the outermost SELECT (outside CTEs).

    For a ``CREATE TABLE x AS SELECT ...`` or ``INSERT INTO x SELECT ...``,
    targets the main subquery. For a ``WITH ... SELECT ...``,
    takes the root ``Select`` (which is not a CTE).
    """
    if isinstance(tree, exp.Select):
        return tree
    # For CREATE/INSERT, the SELECT is in ``expression``.
    expression = tree.args.get("expression") if hasattr(tree, "args") else None
    if isinstance(expression, exp.Select):
        return expression
    # Fallback: first Select encountered that is not inside a CTE.
    for node in tree.find_all(exp.Select):
        # A Select inside a CTE has an exp.CTE ancestor.
        ancestor = node.parent
        is_in_cte = False
        while ancestor is not None:
            if isinstance(ancestor, exp.CTE):
                is_in_cte = True
                break
            ancestor = ancestor.parent
        if not is_in_cte:
            return node
    return None


def _extract_columns(select: exp.Select) -> list[ParsedColumn]:
    """Extracts columns from a SELECT (with alias if present)."""
    columns: list[ParsedColumn] = []
    for expression in select.expressions:
        if isinstance(expression, exp.Alias):
            name = expression.alias_or_name
            inner = expression.this
            expr_sql = inner.sql() if inner is not None else expression.sql()
        else:
            name = expression.alias_or_name or expression.sql()
            expr_sql = expression.sql()
        columns.append(ParsedColumn(name=name, expression=expr_sql))
    return columns


def _extract_filters(tree: exp.Expression) -> list[str]:
    """Returns all WHERE and HAVING clauses as SQL text."""
    filters: list[str] = []
    for clause_type in (exp.Where, exp.Having):
        for node in tree.find_all(clause_type):
            filters.append(node.sql())
    return filters


def _extract_aggregations(tree: exp.Expression) -> list[str]:
    """Returns detected aggregation names (deduplicated, stable order).

    Includes standard aggregation functions (``SUM``, ``COUNT``, ...),
    as well as ``CASE WHEN`` and ``COALESCE`` which are key transformations
    to document.
    """
    seen: set[str] = set()
    aggregations: list[str] = []
    for node in tree.find_all(exp.AggFunc):
        key = type(node).__name__.upper()
        if key not in seen:
            seen.add(key)
            aggregations.append(key)
    for node in tree.find_all(exp.Case):
        if "CASE" not in seen:
            seen.add("CASE")
            aggregations.append("CASE")
        # Only iterate once — break out.
        break
    for node in tree.find_all(exp.Coalesce):
        if "COALESCE" not in seen:
            seen.add("COALESCE")
            aggregations.append("COALESCE")
        break
    return aggregations


_RE_CTE_HEADER = re.compile(
    r"""(?:^|\n)\s*(--[^\n]*)\n\s*(?:WITH\s+|,\s*)?(\w+)\s+AS\s*\(""",
    re.IGNORECASE,
)


def _extract_ctes(tree: exp.Expression, original_sql: str) -> list[ParsedCTE]:
    """Returns CTEs and their role (optional comment on the line above).

    The role heuristic is intentionally simple: look for a ``-- ...``
    comment immediately before ``<name> AS (`` in the original SQL.
    If nothing is found, ``role`` remains ``None``.
    """
    # Build a name → role map from the source text.
    name_to_role: dict[str, str] = {}
    for match in _RE_CTE_HEADER.finditer(original_sql):
        comment = match.group(1).lstrip("- ").strip()
        cte_name = match.group(2)
        if comment:
            name_to_role[cte_name] = comment

    ctes: list[ParsedCTE] = []
    seen: set[str] = set()
    for node in tree.find_all(exp.CTE):
        name = node.alias
        if not name or name in seen:
            continue
        seen.add(name)
        ctes.append(ParsedCTE(name=name, role=name_to_role.get(name)))
    return ctes
