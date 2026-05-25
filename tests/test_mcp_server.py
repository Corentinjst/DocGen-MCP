"""Tests for the MCP tools exposed by ``mcp_server.py``.

The functions ``doc_generator.generate`` and ``doc_generator.preview``
are mocked: no network or real LLM calls are made.

The tool functions remain directly callable because
``@mcp.tool()`` registers the function with the server but returns
the function object without wrapping.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from mcp_server import generate_doc, list_templates, preview_doc


# ─────────────────────────────────────────────────────────────
# generate_doc
# ─────────────────────────────────────────────────────────────


@patch("mcp_server.generate")
def test_generate_doc_html_returns_mocked_output(mock_generate: Any) -> None:
    """HTML format: the output of `generate` is passed through as-is."""
    mock_generate.return_value = "<html><body>doc</body></html>"

    out = generate_doc(
        files=[{"name": "x.py", "content": "import pandas"}],
        output_format="html",
        project_type="etl",
    )

    assert "<html>" in out
    mock_generate.assert_called_once_with(
        [{"name": "x.py", "content": "import pandas"}],
        output_format="html",
        project_type="etl",
        language=None,
    )


@patch("mcp_server.generate")
def test_generate_doc_markdown_returns_mocked_output(mock_generate: Any) -> None:
    """Markdown format: the `generate` return value is passed through as-is."""
    mock_generate.return_value = "# Doc\n\nContenu."

    out = generate_doc(
        files=[{"name": "x.py", "content": "x = 1"}],
        output_format="markdown",
    )

    assert out.startswith("# ")
    assert mock_generate.call_count == 1


@patch("mcp_server.generate")
def test_generate_doc_invalid_format_returns_error_without_calling_generate(
    mock_generate: Any,
) -> None:
    """Invalid format → readable error, and `generate` is NOT called."""
    out = generate_doc(
        files=[{"name": "x.py", "content": ""}],
        output_format="pdf",
    )

    assert out.startswith("[ERREUR DOCGEN]")
    assert "pdf" in out
    mock_generate.assert_not_called()


@patch("mcp_server.generate")
def test_generate_doc_passes_language(mock_generate: Any) -> None:
    """The requested language is passed through to `generate`."""
    mock_generate.return_value = "# Doc"

    generate_doc(
        files=[{"name": "x.py", "content": "x = 1"}],
        output_format="markdown",
        language="en",
    )

    mock_generate.assert_called_once_with(
        [{"name": "x.py", "content": "x = 1"}],
        output_format="markdown",
        project_type=None,
        language="en",
    )


@patch("mcp_server.generate")
def test_generate_doc_invalid_language_returns_error_without_calling_generate(
    mock_generate: Any,
) -> None:
    """Invalid language → readable error, and `generate` is NOT called."""
    out = generate_doc(
        files=[{"name": "x.py", "content": ""}],
        output_format="markdown",
        language="de",
    )

    assert out.startswith("[ERREUR DOCGEN]")
    assert "de" in out
    mock_generate.assert_not_called()


@patch("mcp_server.generate")
def test_generate_doc_catches_exceptions(mock_generate: Any) -> None:
    """Any exception from `generate` is transformed into an error message."""
    mock_generate.side_effect = RuntimeError("boom")

    out = generate_doc(
        files=[{"name": "x.py", "content": ""}],
        output_format="markdown",
    )

    assert out.startswith("[ERREUR DOCGEN]")
    assert "RuntimeError" in out
    assert "boom" in out


# ─────────────────────────────────────────────────────────────
# list_templates
# ─────────────────────────────────────────────────────────────


def test_list_templates_contains_all_project_types() -> None:
    """The output contains a section for each known project_type."""
    out = list_templates()

    assert "etl" in out
    assert "analyse" in out
    assert "notebook" in out


def test_list_templates_uses_human_section_titles() -> None:
    """The output uses the `title` from the YAML, not the technical `name`."""
    out = list_templates()

    # `description` is mandatory for all types.
    assert "Description générale du projet" in out
    assert "(obligatoire)" in out
    assert "(optionnelle)" in out


# ─────────────────────────────────────────────────────────────
# preview_doc
# ─────────────────────────────────────────────────────────────


@patch("mcp_server.preview")
def test_preview_doc_returns_mocked_plan(mock_preview: Any) -> None:
    """The return value of `preview` is passed through as-is."""
    mock_preview.return_value = "# Plan\n\n## description\n\nRésumé.\n"

    out = preview_doc(
        files=[{"name": "x.py", "content": "x = 1"}],
        project_type="analyse",
    )

    assert "Plan" in out
    mock_preview.assert_called_once_with(
        [{"name": "x.py", "content": "x = 1"}],
        project_type="analyse",
        language=None,
    )


@patch("mcp_server.preview")
def test_preview_doc_catches_exceptions(mock_preview: Any) -> None:
    """Any exception from `preview` is transformed into an error message."""
    mock_preview.side_effect = ValueError("argument invalide")

    out = preview_doc(files=[{"name": "x.py", "content": ""}])

    assert out.startswith("[ERREUR DOCGEN]")
    assert "ValueError" in out
