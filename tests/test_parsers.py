"""Unit tests for the parsers (Python, SQL, notebook)."""

from __future__ import annotations

from pathlib import Path

from parsers.python_parser import (
    DYNAMIC_VALUE,
    ParsedFile,
    parse_python_file,
    parse_python_source,
)
from parsers.sql_parser import (
    ParsedSQLFile,
    parse_sql_file,
    parse_sql_source,
)
from parsers.notebook_parser import (
    ParsedNotebook,
    parse_notebook_file,
)

SAMPLES_DIR = Path(__file__).parent / "samples"


# pytest fixture: creates a minimal Jupyter notebook on disk on the fly.
import nbformat
import pytest


@pytest.fixture
def sample_notebook_path(tmp_path: Path) -> Path:
    """Creates a minimal ``.ipynb`` notebook and returns its path.

    Avoids versioning a binary JSON file in the repo; the full
    notebook structure is readable here.
    """
    nb = nbformat.v4.new_notebook()
    nb.cells = [
        nbformat.v4.new_markdown_cell("# Analyse démo\n\nNotebook de démonstration."),
        nbformat.v4.new_markdown_cell("## Étape 1 — chargement"),
        nbformat.v4.new_code_cell(
            'import pandas as pd\ndf = pd.read_csv("input.csv")'
        ),
        nbformat.v4.new_markdown_cell("   "),  # empty cell — should be ignored
        nbformat.v4.new_markdown_cell("## Étape 2 — export"),
        nbformat.v4.new_code_cell('df.to_parquet("out.parquet")'),
    ]
    path = tmp_path / "sample_notebook.ipynb"
    nbformat.write(nb, str(path))
    return path


# ─────────────────────────────────────────────────────────────
# Nominal case — sample_etl.py fixture
# ─────────────────────────────────────────────────────────────


def test_parse_etl_sample_returns_parsed_file() -> None:
    """Parsing a synthetic ETL populates the expected structure."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    assert isinstance(result, ParsedFile)
    assert result.file_name == "sample_etl.py"
    assert result.parse_errors == []


def test_parse_etl_extracts_imports() -> None:
    """Imports are collected (directly imported modules and via `from`)."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    assert "pandas" in result.imports
    assert "logging" in result.imports


def test_parse_etl_extracts_module_functions() -> None:
    """Module functions are extracted with their typed arguments."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    fn_names = {fn.name for fn in result.functions}
    assert {"load_source", "transform", "save_output"} <= fn_names

    transform = next(fn for fn in result.functions if fn.name == "transform")
    assert transform.arguments == ["df: pd.DataFrame", "factor: int"]
    assert transform.docstring == "Applique une transformation simple."


def test_parse_etl_extracts_classes_and_methods() -> None:
    """Top-level classes and their methods are extracted."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    assert len(result.classes) == 1
    pipeline = result.classes[0]
    assert pipeline.name == "Pipeline"
    assert pipeline.docstring == "Pipeline ETL minimal."
    assert [m.name for m in pipeline.methods] == ["run"]


def test_parse_etl_extracts_global_variables_excludes_private() -> None:
    """Global variables are collected, excluding those prefixed with `_`."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    names = {v.name for v in result.global_variables}
    assert "THRESHOLD" in names
    assert "LABEL" in names
    assert "_PRIVATE" not in names

    threshold = next(v for v in result.global_variables if v.name == "THRESHOLD")
    assert threshold.value == "10"


def test_parse_etl_detects_pandas_inputs_and_outputs() -> None:
    """`pd.read_csv` and `df.to_parquet` are recognised as sources / outputs."""
    result = parse_python_file(SAMPLES_DIR / "sample_etl.py")

    assert any("read_csv" in entry and "input.csv" in entry for entry in result.data_inputs)
    assert any("to_parquet" in entry and "output.parquet" in entry for entry in result.data_outputs)


# ─────────────────────────────────────────────────────────────
# Edge cases
# ─────────────────────────────────────────────────────────────


def test_parse_empty_file_returns_empty_lists() -> None:
    """An empty file raises no error and returns empty lists."""
    result = parse_python_file(SAMPLES_DIR / "sample_empty.py")

    assert result.parse_errors == []
    assert result.imports == []
    assert result.functions == []
    assert result.classes == []
    assert result.global_variables == []
    assert result.data_inputs == []
    assert result.data_outputs == []


def test_parse_syntax_error_returns_readable_message_not_exception() -> None:
    """An invalid file returns a readable `parse_errors`, without raising."""
    result = parse_python_file(SAMPLES_DIR / "sample_broken.py")

    assert result.parse_errors, "parse_errors doit être non vide"
    assert "syntaxe" in result.parse_errors[0].lower() or "ligne" in result.parse_errors[0].lower()


def test_parse_missing_file_returns_error_not_exception() -> None:
    """A non-existent path returns `parse_errors` rather than raising."""
    result = parse_python_file(SAMPLES_DIR / "does_not_exist.py")

    assert result.parse_errors
    assert "Lecture impossible" in result.parse_errors[0]


# ─────────────────────────────────────────────────────────────
# Dynamic detection (non-literal argument)
# ─────────────────────────────────────────────────────────────


def test_pandas_call_with_dynamic_arg_marks_as_dynamic() -> None:
    """If the argument of `pd.read_*` is not a literal, it is marked `<dynamic>`."""
    source = """
import pandas as pd

def load(path):
    return pd.read_csv(path)
"""
    result = parse_python_source(source, file_name="dynamic.py")
    assert any(DYNAMIC_VALUE in entry for entry in result.data_inputs)


# ═════════════════════════════════════════════════════════════
# Tests — SQL parser
# ═════════════════════════════════════════════════════════════


def test_sql_simple_extracts_source_tables() -> None:
    """A SELECT/JOIN surfaces the source tables (without alias)."""
    result = parse_sql_file(SAMPLES_DIR / "sample_simple.sql")

    assert isinstance(result, ParsedSQLFile)
    assert result.parse_errors == []
    assert set(result.source_tables) == {"clients", "ventes"}


def test_sql_simple_extracts_where_clause() -> None:
    """The `WHERE` clause is kept as SQL text."""
    result = parse_sql_file(SAMPLES_DIR / "sample_simple.sql")

    assert any("WHERE" in f for f in result.filters)
    assert any("actif" in f.lower() for f in result.filters)


def test_sql_cte_columns_keep_alias_and_expression() -> None:
    """A column `SUM(x) AS total` gives `name=segment`/`expression=SUM(x)`."""
    result = parse_sql_file(SAMPLES_DIR / "sample_cte.sql")

    column_names = {c.name for c in result.columns}
    assert {"id", "ca_total", "segment", "nb_ventes"} <= column_names

    segment = next(c for c in result.columns if c.name == "segment")
    assert "CASE" in segment.expression.upper()


def test_sql_cte_detects_ctes_and_excludes_from_sources() -> None:
    """CTE names are collected and do not pollute `source_tables`."""
    result = parse_sql_file(SAMPLES_DIR / "sample_cte.sql")

    cte_names = {c.name for c in result.ctes}
    assert {"clients_actifs", "ca_par_client"} <= cte_names

    # CTEs must not appear in source_tables.
    assert "clients_actifs" not in result.source_tables
    assert "ca_par_client" not in result.source_tables
    # Real physical tables, yes.
    assert {"clients", "ventes"} <= set(result.source_tables)


def test_sql_cte_detects_aggregations() -> None:
    """Aggregations (`SUM`, `COUNT`, `CASE`, `COALESCE`) are surfaced."""
    result = parse_sql_file(SAMPLES_DIR / "sample_cte.sql")

    assert "SUM" in result.aggregations
    assert "COUNT" in result.aggregations
    assert "CASE" in result.aggregations
    assert "COALESCE" in result.aggregations


def test_sql_dbt_ref_and_source_become_table_names() -> None:
    """`{{ ref('x') }}` and `{{ source('a','b') }}` are substituted."""
    result = parse_sql_file(SAMPLES_DIR / "sample_dbt.sql")

    assert result.is_dbt is True
    assert result.parse_errors == []
    # ref('clients') → clients
    assert "clients" in result.source_tables
    # source('crm', 'comptes') → crm.comptes
    assert "crm.comptes" in result.source_tables


def test_sql_dbt_uses_file_stem_as_output_table() -> None:
    """For a dbt model without an explicit CREATE, the file name is the target."""
    result = parse_sql_file(SAMPLES_DIR / "sample_dbt.sql")

    assert result.output_tables == ["sample_dbt"]


def test_sql_broken_returns_parse_errors_not_exception() -> None:
    """Syntactically invalid SQL returns a non-empty `parse_errors`."""
    result = parse_sql_file(SAMPLES_DIR / "sample_broken.sql")

    assert result.parse_errors, "parse_errors doit être non vide"
    assert "SQL" in result.parse_errors[0] or "syntaxe" in result.parse_errors[0].lower()


def test_sql_missing_file_returns_error_not_exception() -> None:
    """A non-existent SQL path returns a readable message."""
    result = parse_sql_file(SAMPLES_DIR / "does_not_exist.sql")

    assert result.parse_errors
    assert "Lecture impossible" in result.parse_errors[0]


def test_sql_create_extracts_output_table() -> None:
    """`CREATE TABLE x AS SELECT ...` surfaces `x` in output_tables."""
    sql = "CREATE TABLE analytics.kpi AS SELECT id, SUM(montant) AS total FROM ventes GROUP BY id"
    result = parse_sql_source(sql, file_name="create.sql")

    assert result.parse_errors == []
    assert any("kpi" in t for t in result.output_tables)
    # The target table must not be listed as a source.
    assert "ventes" in result.source_tables
    assert not any("kpi" in t for t in result.source_tables)


# ═════════════════════════════════════════════════════════════
# Tests — notebook parser
# ═════════════════════════════════════════════════════════════


def test_notebook_extracts_title(sample_notebook_path: Path) -> None:
    """The first `# Title` markdown heading becomes `title`."""
    result = parse_notebook_file(sample_notebook_path)

    assert isinstance(result, ParsedNotebook)
    assert result.parse_errors == []
    assert result.title == "Analyse démo"


def test_notebook_narrative_structure_preserves_order(sample_notebook_path: Path) -> None:
    """Markdown headings are collected in order, with their level."""
    result = parse_notebook_file(sample_notebook_path)

    assert result.narrative_structure[0] == "# Analyse démo"
    assert "## Étape 1 — chargement" in result.narrative_structure
    assert "## Étape 2 — export" in result.narrative_structure
    # Order preserved: Étape 1 before Étape 2.
    idx1 = result.narrative_structure.index("## Étape 1 — chargement")
    idx2 = result.narrative_structure.index("## Étape 2 — export")
    assert idx1 < idx2


def test_notebook_extracts_imports_via_python_parser(sample_notebook_path: Path) -> None:
    """Imports from code cells are detected (Python parser reuse)."""
    result = parse_notebook_file(sample_notebook_path)

    assert "pandas" in result.imports


def test_notebook_detects_pandas_inputs(sample_notebook_path: Path) -> None:
    """`pd.read_csv("input.csv")` appears in `data_inputs`."""
    result = parse_notebook_file(sample_notebook_path)

    assert any("read_csv" in entry and "input.csv" in entry for entry in result.data_inputs)


def test_notebook_detects_pandas_outputs(sample_notebook_path: Path) -> None:
    """`df.to_parquet("out.parquet")` appears in `data_outputs`."""
    result = parse_notebook_file(sample_notebook_path)

    assert any("to_parquet" in entry and "out.parquet" in entry for entry in result.data_outputs)


def test_notebook_ignores_empty_cells(sample_notebook_path: Path) -> None:
    """Empty cells or cells containing only whitespace are ignored."""
    result = parse_notebook_file(sample_notebook_path)

    # 6 cells total in the fixture, 1 empty → 5 retained.
    assert len(result.cells) == 5


def test_notebook_corrupted_file_returns_error_not_exception(tmp_path: Path) -> None:
    """A non-JSON file returns `parse_errors`, not an exception."""
    bad = tmp_path / "broken.ipynb"
    bad.write_text("ceci n'est pas du JSON", encoding="utf-8")

    result = parse_notebook_file(bad)

    assert result.parse_errors
    assert "illisible" in result.parse_errors[0].lower() or "json" in result.parse_errors[0].lower()


def test_notebook_missing_file_returns_error_not_exception() -> None:
    """A non-existent notebook path returns a readable message."""
    result = parse_notebook_file("/nope/does_not_exist.ipynb")

    assert result.parse_errors
    assert "Lecture impossible" in result.parse_errors[0]
