"""Test script: generates DocGen MCP's own HTML documentation.

Uses exactly the same pipeline as the MCP server, but calls it
directly (without going through fastmcp / stdio / OpenWebUI). Validates
end-to-end that the parse → prompt → LLM → render chain works with
the LLM provider configured in ``.env``.

Files read: only the project's business modules are included
(parsers, generators, config, MCP entry point). Tests, fixtures,
Jinja2 templates and this script itself are intentionally excluded.

Usage:
    python scripts/generate_self_doc.py             # → output/docgen_self.html
    python scripts/generate_self_doc.py --format markdown  # → output/docgen_self.md
    python scripts/generate_self_doc.py --type etl  # force the project type
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# The script is run from the project root; we ensure that imports for
# `config`, `generators.*`, etc. work by adding the root to PYTHONPATH
# if needed.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config import settings  # noqa: E402
from generators.doc_generator import generate  # noqa: E402


# ─────────────────────────────────────────────────────────────
# File selection
# ─────────────────────────────────────────────────────────────

# Business files of the project — we exclude tests/, samples/, templates/
# and this script itself to avoid polluting the LLM prompt.
_FILES_TO_DOCUMENT: list[Path] = [
    _PROJECT_ROOT / "mcp_server.py",
    _PROJECT_ROOT / "config.py",
    _PROJECT_ROOT / "parsers" / "python_parser.py",
    _PROJECT_ROOT / "parsers" / "sql_parser.py",
    _PROJECT_ROOT / "parsers" / "notebook_parser.py",
    _PROJECT_ROOT / "generators" / "prompt_builder.py",
    _PROJECT_ROOT / "generators" / "doc_generator.py",
]


def _collect_files() -> list[dict[str, str]]:
    """Reads business files and returns them in the format expected by ``generate``."""
    files: list[dict[str, str]] = []
    for path in _FILES_TO_DOCUMENT:
        if not path.exists():
            logging.warning("Fichier introuvable, ignoré : %s", path)
            continue
        # Relative path from the project root, for readable links.
        relative = path.relative_to(_PROJECT_ROOT).as_posix()
        files.append({"name": relative, "content": path.read_text(encoding="utf-8")})
    return files


# ─────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────


def main() -> None:
    """Generates the documentation and writes the result to ``output/docgen_self.<ext>``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--format",
        choices=("html", "markdown"),
        default="html",
        help="Format de sortie (défaut : html).",
    )
    parser.add_argument(
        "--type",
        choices=("etl", "analyse", "notebook"),
        default=None,
        help="Type de projet (défaut : inféré automatiquement).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    logger = logging.getLogger("generate_self_doc")

    logger.info("Modèle LLM utilisé : %s", settings.LLM_MODEL)
    logger.info("Format de sortie : %s", args.format)
    if args.type:
        logger.info("Type de projet forcé : %s", args.type)
    else:
        logger.info("Type de projet : inféré automatiquement")

    files = _collect_files()
    logger.info("Fichiers transmis au pipeline : %d", len(files))

    logger.info("Appel du LLM en cours — cela peut prendre 10 à 60 secondes…")
    rendered = generate(files, output_format=args.format, project_type=args.type)

    output_dir = Path(settings.OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    extension = "html" if args.format == "html" else "md"
    output_path = output_dir / f"docgen_self.{extension}"
    output_path.write_text(rendered, encoding="utf-8")

    logger.info("Documentation générée : %s", output_path)
    if rendered.lstrip().startswith(("# Erreur", "<!DOCTYPE html><html lang='fr'><body><h1>Erreur")):
        logger.warning("Le LLM a renvoyé un message d'erreur — voir le fichier ci-dessus.")
        sys.exit(2)


if __name__ == "__main__":
    main()
