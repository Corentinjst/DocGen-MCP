"""Orchestrator for the full pipeline: parsing → prompt → LLM → rendering.

Exposes two functions:

* ``generate(files, output_format, project_type=None) -> str`` — produces
  the final documentation (HTML or Markdown).
* ``preview(files, project_type=None) -> str`` — produces a quick
  documentation outline, without Jinja2 rendering.

LLM errors (JSON parsing, network, etc.) are caught and returned as
readable messages, in line with CLAUDE.md (line 90). No exception
propagates to ``mcp_server.py``.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any, Literal

from litellm.exceptions import OpenAIError
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import settings
from generators.prompt_builder import (
    LLMOutputError,
    SUPPORTED_LANGUAGES,
    build_preview_prompt,
    build_prompt,
    call_llm,
)
from parsers.notebook_parser import parse_notebook_file
from parsers.python_parser import parse_python_source
from parsers.sql_parser import parse_sql_source

logger = logging.getLogger(__name__)


_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_TEMPLATES_DIR = _PROJECT_ROOT / "templates"
_TEMPLATE_CONFIG_PATH = _TEMPLATES_DIR / "template_config.yaml"


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────


# Localised strings used by the orchestrator (outside Jinja2 templates).
_LOCALE = {
    "fr": {
        "unsupported_ext": "Extension non prise en charge — fichier non analysé.",
        "preview_title": "Plan de la documentation",
        "preview_failed": "# Erreur — la génération du plan a échoué",
        "placeholder": "[À COMPLÉTER]",
    },
    "en": {
        "unsupported_ext": "Unsupported extension — file not analyzed.",
        "preview_title": "Documentation outline",
        "preview_failed": "# Error — outline generation failed",
        "placeholder": "[TO BE COMPLETED]",
    },
}


def _resolve_language(language: str | None) -> str:
    """Returns a supported language, falling back to ``settings.DEFAULT_LANGUAGE``."""
    candidate = language or settings.DEFAULT_LANGUAGE
    return candidate if candidate in SUPPORTED_LANGUAGES else settings.DEFAULT_LANGUAGE


def generate(
    files: list[dict],
    output_format: Literal["html", "markdown"],
    project_type: str | None = None,
    language: str | None = None,
) -> str:
    """Full pipeline: parses files, calls the LLM, renders the documentation.

    Args:
        files: List ``[{"name": "x.py", "content": "..."}]``.
        output_format: ``"html"`` (SharePoint) or ``"markdown"`` (README).
        project_type: ``"etl"``, ``"analyse"``, ``"notebook"``. Inferred if
            left as ``None``.
        language: ``"fr"`` or ``"en"``. If ``None``, uses
            ``settings.DEFAULT_LANGUAGE``. An unknown value falls back to the default.

    Returns:
        The rendered documentation (HTML or Markdown). A readable error
        string is returned on LLM failure.
    """
    resolved_language = _resolve_language(language)
    parsed_files, unparsed_files = _dispatch_parsers(files)
    resolved_type = project_type or _infer_project_type(files, parsed_files)
    template_config = _load_template_config()
    enabled = [
        section["name"]
        for section in template_config["sections"]
        if resolved_type in section["project_types"]
    ]

    messages = build_prompt(
        parsed_files, template_config, resolved_type, language=resolved_language
    )

    try:
        llm_output = call_llm(messages)
    except (LLMOutputError, OpenAIError) as exc:
        return _render_error(exc, output_format, resolved_language)
    except Exception as exc:  # noqa: BLE001 — safety net
        return _render_error(exc, output_format, resolved_language)

    # All unparsable files are surfaced in `limitations`.
    if unparsed_files:
        limitations = list(llm_output.get("limitations") or [])
        for name in unparsed_files:
            limitations.append(
                {
                    "area": name,
                    "note": _LOCALE[resolved_language]["unsupported_ext"],
                }
            )
        llm_output["limitations"] = limitations

    return _render(
        llm_output,
        enabled_sections=enabled,
        template_config=template_config,
        output_format=output_format,
        project_type=resolved_type,
        language=resolved_language,
    )


def preview(
    files: list[dict],
    project_type: str | None = None,
    language: str | None = None,
) -> str:
    """Produces a quick documentation outline (without Jinja2 rendering).

    Args:
        files: List ``[{"name": ..., "content": ...}]``.
        project_type: Same as ``generate``.
        language: ``"fr"`` or ``"en"`` (default ``settings.DEFAULT_LANGUAGE``).

    Returns:
        A Markdown text listing the planned sections and their summary.
    """
    resolved_language = _resolve_language(language)
    locale = _LOCALE[resolved_language]
    parsed_files, _ = _dispatch_parsers(files)
    resolved_type = project_type or _infer_project_type(files, parsed_files)
    messages = build_preview_prompt(
        parsed_files, resolved_type, language=resolved_language
    )

    try:
        plan_output = call_llm(messages, max_tokens=512)
    except (LLMOutputError, OpenAIError) as exc:
        return f"{locale['preview_failed']}\n\n{exc}"
    except Exception as exc:  # noqa: BLE001
        return f"{locale['preview_failed']}\n\n{exc}"

    plan = plan_output.get("plan", []) if isinstance(plan_output, dict) else []
    lines = [f"# {locale['preview_title']} ({resolved_type})", ""]
    for entry in plan:
        section = entry.get("section", locale["placeholder"])
        summary = entry.get("summary", locale["placeholder"])
        lines.append(f"## {section}\n\n{summary}\n")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# Parser dispatcher
# ─────────────────────────────────────────────────────────────


def _dispatch_parsers(files: list[dict]) -> tuple[list[Any], list[str]]:
    """Calls the appropriate parser based on each file's extension.

    Returns:
        ``(parsed_files, unparsed_file_names)``.
    """
    parsed: list[Any] = []
    unparsed: list[str] = []

    for f in files:
        name = f.get("name", "<inconnu>")
        content = f.get("content", "")
        ext = Path(name).suffix.lower()

        if ext == ".py":
            parsed.append(parse_python_source(content, file_name=name))
        elif ext == ".sql":
            parsed.append(parse_sql_source(content, file_name=name))
        elif ext == ".ipynb":
            parsed.append(_parse_notebook_from_content(name, content))
        else:
            unparsed.append(name)

    return parsed, unparsed


def _parse_notebook_from_content(name: str, content: str) -> Any:
    """Writes notebook content to a temporary file for ``nbformat``."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".ipynb", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        return parse_notebook_file(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)


# ─────────────────────────────────────────────────────────────
# project_type inference
# ─────────────────────────────────────────────────────────────


def _infer_project_type(files: list[dict], parsed_files: list[Any]) -> str:
    """Guesses the project type using simple heuristics.

    - A SQL file with ``is_dbt=True`` → ``"etl"``.
    - Majority of ``.ipynb`` among the files → ``"notebook"``.
    - Otherwise → ``"analyse"``.
    """
    for p in parsed_files:
        if getattr(p, "is_dbt", False):
            return "etl"

    if files:
        nb_count = sum(
            1 for f in files if Path(f.get("name", "")).suffix.lower() == ".ipynb"
        )
        if nb_count / len(files) >= 0.5:
            return "notebook"

    return "analyse"


# ─────────────────────────────────────────────────────────────
# Jinja2 rendering + error handling
# ─────────────────────────────────────────────────────────────


def _load_template_config() -> dict:
    """Loads ``templates/template_config.yaml``."""
    with _TEMPLATE_CONFIG_PATH.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _render(
    llm_output: dict,
    enabled_sections: list[str],
    template_config: dict,
    output_format: str,
    project_type: str,
    language: str = "fr",
) -> str:
    """Renders the final documentation via Jinja2.

    The template is chosen based on both format AND language: ``_en`` suffix for
    English (``doc_template_en.md`` / ``doc_template_en.html``), otherwise the
    default French files.
    """
    suffix = "_en" if language == "en" else ""
    extension = "html" if output_format == "html" else "md"
    template_name = f"doc_template{suffix}.{extension}"
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
        keep_trailing_newline=True,
    )
    template = env.get_template(template_name)

    project = dict(llm_output.get("project") or {})
    project.setdefault("type", project_type)

    context = {
        "project": project,
        "enabled_sections": enabled_sections,
        "source_tables": llm_output.get("source_tables") or [],
        "output_tables": llm_output.get("output_tables") or [],
        "transformations": llm_output.get("transformations") or [],
        "dependencies": llm_output.get("dependencies") or [],
        "glossary": llm_output.get("glossary") or [],
        "limitations": llm_output.get("limitations") or [],
        "markdown_options": template_config.get("markdown_options", {}),
    }
    return template.render(**context)


_ERROR_TITLE = {
    "fr": "Erreur — la génération de documentation a échoué",
    "en": "Error — documentation generation failed",
}


def _render_error(exc: Exception, output_format: str, language: str = "fr") -> str:
    """Returns a readable error message (Markdown or simple HTML)."""
    title = _ERROR_TITLE.get(language, _ERROR_TITLE["fr"])
    if output_format == "html":
        return (
            f"<!DOCTYPE html><html lang='{language}'><body>"
            f"<h1>{title}</h1>"
            f"<pre>{exc}</pre></body></html>"
        )
    return f"# {title}\n\n{exc}"
