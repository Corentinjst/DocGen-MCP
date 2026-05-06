"""MCP entry point — exposes DocGen tools to OpenWebUI via ``fastmcp``.

No business logic here: this file only handles the definition of the
three MCP tools and delegates all processing to
``generators/doc_generator.py``.

Exposed tools:
    - ``generate_doc``   : generates complete project documentation.
    - ``list_templates`` : describes active sections per project type.
    - ``preview_doc``    : produces a quick documentation outline.
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from fastmcp import FastMCP

from config import settings
from generators.doc_generator import generate, preview

logger = logging.getLogger(__name__)


mcp = FastMCP("docgen-mcp")


# Path to the template configuration file — read by ``list_templates``.
_TEMPLATE_CONFIG_PATH = Path(__file__).resolve().parent / "templates" / "template_config.yaml"

# Prefix used to signal a user-readable error.
_ERR_PREFIX = "[ERREUR DOCGEN]"

# Project types recognised by DocGen.
_PROJECT_TYPES = ("etl", "analyse", "notebook")

# Output languages recognised by DocGen.
_LANGUAGES = ("fr", "en")


# ─────────────────────────────────────────────────────────────
# Tool 1 — generate_doc
# ─────────────────────────────────────────────────────────────


@mcp.tool()
def generate_doc(
    files: list[dict],
    output_format: str = "markdown",
    project_type: str | None = None,
    language: str | None = None,
) -> str:
    """Generates complete documentation for a data project from the provided files.

    This tool analyses the supplied code files (Python, SQL, or Jupyter
    notebooks), calls a language model to write structured documentation,
    then renders the result in the requested format (HTML or Markdown).

    Args:
        files: List of files in the format
            ``[{"name": "file.py", "content": "..."}, ...]``. Content is
            passed directly (not a path). Supported extensions: ``.py``,
            ``.sql`` (including dbt with ``ref()`` / ``source()``), ``.ipynb``.
        output_format: Output format. Accepted values:
            ``"html"`` (for SharePoint) or ``"markdown"`` (for a Git README).
            Default: ``"markdown"``.
        project_type: Project type, one of ``"etl"``, ``"analyse"``, or
            ``"notebook"``. If ``None`` (default), the type is inferred
            automatically from the file contents.
        language: Documentation language, one of ``"fr"`` (French) or
            ``"en"`` (English). If ``None`` (default), the configured
            language (``DEFAULT_LANGUAGE``, French by default) is used.

    Returns:
        The rendered documentation as a string (HTML or Markdown).
        On failure, a string prefixed with ``[ERREUR DOCGEN]`` is
        returned instead — no exception is raised.
    """
    if output_format not in ("html", "markdown"):
        return (
            f"{_ERR_PREFIX} Format de sortie invalide : '{output_format}'. "
            "Valeurs acceptées : 'html' ou 'markdown'."
        )

    if language is not None and language not in _LANGUAGES:
        return (
            f"{_ERR_PREFIX} Langue invalide : '{language}'. "
            "Valeurs acceptées : 'fr' ou 'en'."
        )

    try:
        return generate(
            files,
            output_format=output_format,
            project_type=project_type,
            language=language,
        )
    except Exception as exc:  # noqa: BLE001 — MCP facade: no stack trace to client
        logger.exception("Échec de generate_doc")
        return f"{_ERR_PREFIX} {type(exc).__name__}: {exc}"


# ─────────────────────────────────────────────────────────────
# Tool 2 — list_templates
# ─────────────────────────────────────────────────────────────


@mcp.tool()
def list_templates() -> str:
    """Describes active sections per project type (etl / analyse / notebook).

    Reads the template configuration and returns a Markdown description
    listing, for each supported project type, the sections that will be
    included in the generated documentation, in order and with their
    mandatory or optional status.

    Returns:
        A Markdown string ready to be displayed in a chat.
    """
    try:
        with _TEMPLATE_CONFIG_PATH.open(encoding="utf-8") as fh:
            config = yaml.safe_load(fh)
    except OSError as exc:
        logger.exception("Lecture template_config.yaml échouée")
        return f"{_ERR_PREFIX} Lecture template_config.yaml impossible : {exc}"

    sections = config.get("sections", []) if isinstance(config, dict) else []

    lines: list[str] = ["# Templates de documentation disponibles", ""]
    for project_type in _PROJECT_TYPES:
        lines.append(f"## Type de projet : {project_type}")
        lines.append("")
        lines.append("Sections actives (dans l'ordre) :")
        lines.append("")
        index = 1
        for section in sections:
            if project_type not in section.get("project_types", []):
                continue
            title = section.get("title", section.get("name", "[Sans titre]"))
            kind = "obligatoire" if section.get("required") else "optionnelle"
            lines.append(f"{index}. **{title}** ({kind})")
            index += 1
        if index == 1:
            lines.append("_Aucune section configurée pour ce type._")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ─────────────────────────────────────────────────────────────
# Tool 3 — preview_doc
# ─────────────────────────────────────────────────────────────


@mcp.tool()
def preview_doc(
    files: list[dict],
    project_type: str | None = None,
    language: str | None = None,
) -> str:
    """Produces a quick outline of the documentation.

    Unlike ``generate_doc``, this tool does not generate detailed content:
    it only lists the sections that will be included, with a one-sentence
    summary per section. Useful for validating scope before launching a
    full generation.

    Args:
        files: List ``[{"name": "...", "content": "..."}]`` — same format as
            ``generate_doc``.
        project_type: ``"etl"``, ``"analyse"``, ``"notebook"`` or ``None``
            (inferred automatically).
        language: Outline language, one of ``"fr"`` or ``"en"``. If ``None``
            (default), the configured language (``DEFAULT_LANGUAGE``) is used.

    Returns:
        A documentation outline in Markdown format. On error,
        a string prefixed with ``[ERREUR DOCGEN]``.
    """
    if language is not None and language not in _LANGUAGES:
        return (
            f"{_ERR_PREFIX} Langue invalide : '{language}'. "
            "Valeurs acceptées : 'fr' ou 'en'."
        )

    try:
        return preview(files, project_type=project_type, language=language)
    except Exception as exc:  # noqa: BLE001 — MCP facade
        logger.exception("Échec de preview_doc")
        return f"{_ERR_PREFIX} {type(exc).__name__}: {exc}"


# ─────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────


def main() -> None:
    """Configures logging then starts the MCP server."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    logger.info("Démarrage DocGen MCP")
    logger.info("Modèle LLM : %s", settings.LLM_MODEL)
    logger.info("Format par défaut : %s", settings.DEFAULT_FORMAT)
    logger.info("Répertoire de sortie : %s", settings.OUTPUT_DIR)
    mcp.run()


if __name__ == "__main__":
    main()
