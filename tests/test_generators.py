"""Tests for the ``generators/`` modules — no real LLM calls.

In line with CLAUDE.md (line 134), ``litellm.completion`` is mocked
in all tests: no network calls are made.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import nbformat
import pytest

from generators.doc_generator import generate, preview
from generators.prompt_builder import (
    LLMOutputError,
    _extract_json,
    build_prompt,
    build_preview_prompt,
)


# ─────────────────────────────────────────────────────────────
# Helpers — mocked LLM response factories
# ─────────────────────────────────────────────────────────────


def _make_completion_response(content: str) -> dict[str, Any]:
    """Mimics the return form of ``litellm.completion``."""
    return {"choices": [{"message": {"content": content}}]}


# Minimal valid JSON conforming to the schema expected by the template.
_VALID_LLM_JSON = json.dumps(
    {
        "project": {
            "name": "ProjetTest",
            "description": "Pipeline de démo agrégeant les ventes.",
            "type": "etl",
        },
        "source_tables": [
            {
                "name": "raw.clients",
                "role": "Référentiel clients",
                "columns": [
                    {"name": "id", "type": "int", "used_for": "jointure"}
                ],
                "filters": ["actif = true"],
            }
        ],
        "output_tables": [
            {
                "name": "analytics.kpi",
                "description": "KPI mensuel par client",
                "columns": [
                    {"name": "ca_total", "type": "numeric", "rule": "SUM(montant)"}
                ],
            }
        ],
        "transformations": [
            {
                "step_name": "Agrégation mensuelle",
                "description": "Somme des ventes par client et par mois.",
                "pseudocode": "SELECT client_id, SUM(montant) GROUP BY client_id, mois",
            }
        ],
        "dependencies": [
            {
                "source_file": "pipeline.py",
                "consumes": ["raw.clients"],
                "produces": ["analytics.kpi"],
            }
        ],
        "glossary": [{"term": "KPI", "definition": "Key Performance Indicator"}],
        "limitations": [],
    },
    ensure_ascii=False,
)


# ─────────────────────────────────────────────────────────────
# Tests — _extract_json (noisy LLM output parser)
# ─────────────────────────────────────────────────────────────


def test_extract_json_handles_direct_json() -> None:
    """Pure JSON → returned as-is."""
    assert _extract_json('{"a": 1}') == {"a": 1}


def test_extract_json_handles_markdown_code_block() -> None:
    """```json ... ``` block around JSON → cleanly extracted."""
    text = "Voici la réponse :\n\n```json\n{\"a\": 1}\n```\n"
    assert _extract_json(text) == {"a": 1}


def test_extract_json_falls_back_to_slice() -> None:
    """Text before and after JSON → slice between first { and last }."""
    text = 'Voici : {"a": 1} fin.'
    assert _extract_json(text) == {"a": 1}


def test_extract_json_raises_when_unparsable() -> None:
    """No JSON in the text → ``LLMOutputError``."""
    with pytest.raises(LLMOutputError):
        _extract_json("juste du texte sans JSON")


# ─────────────────────────────────────────────────────────────
# Tests — build_prompt / build_preview_prompt (no LLM call)
# ─────────────────────────────────────────────────────────────


def test_build_prompt_includes_enabled_sections() -> None:
    """Only the active sections for the `project_type` are requested from the LLM."""
    config = {
        "sections": [
            {"name": "description", "project_types": ["etl", "analyse"]},
            {"name": "dependencies", "project_types": ["etl"]},
            {"name": "glossary", "project_types": ["analyse"]},
        ]
    }
    messages = build_prompt([], config, project_type="etl")

    user_content = messages[1]["content"]
    assert "- description" in user_content
    assert "- dependencies" in user_content
    assert "- glossary" not in user_content  # disabled for etl


def test_build_preview_prompt_is_lightweight() -> None:
    """The preview prompt does not contain the detailed JSON schema."""
    messages = build_preview_prompt([], "analyse")

    user_content = messages[1]["content"]
    assert "plan" in user_content.lower()
    assert "## Sections actives" not in user_content


# ─────────────────────────────────────────────────────────────
# Tests — generate() with mocked litellm
# ─────────────────────────────────────────────────────────────


@patch("generators.prompt_builder.litellm.completion")
def test_generate_html_contains_expected_structure(mock_completion: Any) -> None:
    """HTML format: output contains `<h1>`, the project name and a section."""
    mock_completion.return_value = _make_completion_response(_VALID_LLM_JSON)

    files = [{"name": "pipeline.py", "content": "import pandas as pd\n"}]
    html = generate(files, output_format="html", project_type="etl")

    assert "<h1>" in html
    assert "ProjetTest" in html
    assert "Tables sources" in html
    assert "raw.clients" in html


@patch("generators.prompt_builder.litellm.completion")
def test_generate_markdown_contains_toc_and_title(mock_completion: Any) -> None:
    """Markdown format: H1 title, table of contents (toc=true) and project name present."""
    mock_completion.return_value = _make_completion_response(_VALID_LLM_JSON)

    files = [{"name": "pipeline.py", "content": "import pandas as pd\n"}]
    md = generate(files, output_format="markdown", project_type="etl")

    assert md.lstrip().startswith("# ProjetTest")
    assert "## Sommaire" in md
    assert "Tables sources" in md


@patch("generators.prompt_builder.litellm.completion")
def test_generate_infers_etl_when_dbt_file_present(mock_completion: Any) -> None:
    """`project_type` not passed + dbt file → inferred as `etl`."""
    mock_completion.return_value = _make_completion_response(_VALID_LLM_JSON)

    dbt_sql = "SELECT * FROM {{ ref('clients') }}"
    files = [{"name": "model.sql", "content": dbt_sql}]
    md = generate(files, output_format="markdown")  # no project_type

    assert "type de projet : **etl**" in md


@patch("generators.prompt_builder.litellm.completion")
def test_generate_extracts_json_from_markdown_wrapper(mock_completion: Any) -> None:
    """LLM responding with ```json ... ``` → JSON is still extracted."""
    wrapped = f"Voici :\n```json\n{_VALID_LLM_JSON}\n```"
    mock_completion.return_value = _make_completion_response(wrapped)

    files = [{"name": "pipeline.py", "content": "import pandas as pd\n"}]
    html = generate(files, output_format="html", project_type="etl")

    assert "ProjetTest" in html


@patch("generators.prompt_builder.litellm.completion")
def test_generate_returns_readable_error_on_invalid_llm_output(
    mock_completion: Any,
) -> None:
    """LLM responding with garbage → readable error message, no exception."""
    mock_completion.return_value = _make_completion_response("totalement non-JSON")

    files = [{"name": "pipeline.py", "content": "import pandas as pd\n"}]
    md = generate(files, output_format="markdown", project_type="etl")

    assert md.startswith("# Erreur")
    assert "génération" in md.lower()


@patch("generators.prompt_builder.litellm.completion")
def test_preview_returns_plan_with_section_titles(mock_completion: Any) -> None:
    """`preview()` returns Markdown with the proposed sections."""
    plan_json = json.dumps(
        {
            "plan": [
                {"section": "description", "summary": "Résumé du projet."},
                {"section": "transformations", "summary": "Les étapes du pipeline."},
            ]
        }
    )
    mock_completion.return_value = _make_completion_response(plan_json)

    files = [{"name": "pipeline.py", "content": "import pandas as pd\n"}]
    md = preview(files, project_type="analyse")

    assert "Plan de la documentation" in md
    assert "## description" in md
    assert "## transformations" in md


# ─────────────────────────────────────────────────────────────
# Mocked integration test — full pipeline with 3 file types
# ─────────────────────────────────────────────────────────────


def _make_minimal_notebook_content() -> str:
    """Returns the JSON content of a minimal serialised notebook."""
    nb = nbformat.v4.new_notebook()
    nb.cells = [
        nbformat.v4.new_markdown_cell("# Notebook démo"),
        nbformat.v4.new_code_cell('import pandas as pd\ndf = pd.read_csv("x.csv")'),
    ]
    return nbformat.writes(nb)


@patch("generators.prompt_builder.litellm.completion")
def test_generate_end_to_end_mixed_files(mock_completion: Any) -> None:
    """Full pipeline: `.py` + `.sql` + `.ipynb` → rendered HTML."""
    mock_completion.return_value = _make_completion_response(_VALID_LLM_JSON)

    files = [
        {"name": "pipeline.py", "content": "import pandas as pd\n"},
        {"name": "model.sql", "content": "SELECT * FROM clients"},
        {"name": "notebook.ipynb", "content": _make_minimal_notebook_content()},
    ]
    html = generate(files, output_format="html", project_type="etl")

    assert "<h1>" in html
    assert "ProjetTest" in html
    # The mock was called exactly once (one LLM call per generation).
    assert mock_completion.call_count == 1
