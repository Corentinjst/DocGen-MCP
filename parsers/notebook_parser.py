"""Jupyter notebook (``.ipynb``) parser via ``nbformat``.

Extracts from a notebook:

* code and markdown cells (with their textual outputs),
* the notebook title (first ``# Title`` markdown heading),
* the narrative structure (all markdown headings in order),
* imports and pandas ``read_*`` / ``to_*`` calls
  (reusing ``python_parser.parse_python_source`` on the
  concatenation of code cells).

Like the other parsers, never raises exceptions: any problem
is recorded in ``parse_errors`` (cf. CLAUDE.md line 90).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import nbformat
from nbformat.reader import NotJSONError

from parsers.python_parser import parse_python_source

logger = logging.getLogger(__name__)


# Maximum length kept per textual output — avoids exploding the LLM prompt.
_MAX_OUTPUT_CHARS = 200

# Regex for detecting markdown headings (#, ##, ###, ...).
_RE_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


# ─────────────────────────────────────────────────────────────
# Data structures
# ─────────────────────────────────────────────────────────────


@dataclass
class ParsedCell:
    """Represents a notebook cell (code or markdown)."""

    index: int
    cell_type: Literal["code", "markdown"]
    source: str
    outputs: list[str] = field(default_factory=list)


@dataclass
class ParsedNotebook:
    """Structured result of parsing a Jupyter notebook.

    Consumed by ``generators/prompt_builder.py`` in the same way as
    ``ParsedFile`` / ``ParsedSQLFile``.
    """

    file_name: str
    title: str | None = None
    cells: list[ParsedCell] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    data_inputs: list[str] = field(default_factory=list)
    data_outputs: list[str] = field(default_factory=list)
    narrative_structure: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────


def parse_notebook_file(path: str | Path) -> ParsedNotebook:
    """Parses a Jupyter notebook from its path.

    Args:
        path: Path to the ``.ipynb`` file.

    Returns:
        A ``ParsedNotebook`` whose ``parse_errors`` is populated on
        error (unreadable file, corrupted JSON, unknown version).
    """
    path = Path(path)
    parsed = ParsedNotebook(file_name=path.name)

    try:
        nb = nbformat.read(str(path), as_version=4)
    except FileNotFoundError as exc:
        msg = f"Lecture impossible : {exc}"
        logger.warning("Notebook introuvable : %s", path)
        parsed.parse_errors.append(msg)
        return parsed
    except (NotJSONError, OSError) as exc:
        msg = f"Notebook illisible : {exc}"
        logger.warning("Notebook illisible %s : %s", path, exc)
        parsed.parse_errors.append(msg)
        return parsed
    except Exception as exc:  # noqa: BLE001 — general nbformat tolerance
        msg = f"Erreur inattendue lors du parsing du notebook : {exc}"
        logger.warning("Parsing notebook échoué %s : %s", path, exc)
        parsed.parse_errors.append(msg)
        return parsed

    # Iterate over cells (skip empty ones).
    cells = nb.get("cells", []) if hasattr(nb, "get") else getattr(nb, "cells", [])
    for index, raw_cell in enumerate(cells):
        cell_type = raw_cell.get("cell_type")
        source = raw_cell.get("source", "")
        if isinstance(source, list):
            source = "".join(source)
        if not source.strip():
            continue
        if cell_type not in ("code", "markdown"):
            continue

        outputs = _extract_cell_outputs(raw_cell) if cell_type == "code" else []
        parsed.cells.append(
            ParsedCell(
                index=index,
                cell_type=cell_type,
                source=source,
                outputs=outputs,
            )
        )

    parsed.title = _extract_title(parsed.cells)
    parsed.narrative_structure = _extract_narrative_structure(parsed.cells)

    # Reuse the Python parser on the concatenation of code cells.
    code_only = "\n\n".join(c.source for c in parsed.cells if c.cell_type == "code")
    if code_only.strip():
        py = parse_python_source(code_only, file_name=f"{path.name}::cells")
        parsed.imports = py.imports
        parsed.data_inputs = py.data_inputs
        parsed.data_outputs = py.data_outputs
        for err in py.parse_errors:
            parsed.parse_errors.append(f"Erreur dans le code des cellules : {err}")

    return parsed


# ─────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────


def _extract_cell_outputs(raw_cell: dict) -> list[str]:
    """Returns textual outputs (text/plain) from a code cell.

    Limits each output to ``_MAX_OUTPUT_CHARS`` characters to
    keep the LLM prompt size under control.
    """
    collected: list[str] = []
    for output in raw_cell.get("outputs", []):
        text: str | None = None
        data = output.get("data") if isinstance(output, dict) else None
        if isinstance(data, dict):
            plain = data.get("text/plain")
            if isinstance(plain, list):
                text = "".join(plain)
            elif isinstance(plain, str):
                text = plain
        if text is None:
            raw_text = output.get("text")
            if isinstance(raw_text, list):
                text = "".join(raw_text)
            elif isinstance(raw_text, str):
                text = raw_text
        if text:
            collected.append(text[:_MAX_OUTPUT_CHARS])
    return collected


def _extract_title(cells: list[ParsedCell]) -> str | None:
    """Returns the first level-1 heading (``# Title``) found."""
    for cell in cells:
        if cell.cell_type != "markdown":
            continue
        for line in cell.source.splitlines():
            stripped = line.strip()
            if stripped.startswith("# ") and not stripped.startswith("## "):
                return stripped[2:].strip()
    return None


def _extract_narrative_structure(cells: list[ParsedCell]) -> list[str]:
    """Returns all markdown headings in order of appearance.

    Format kept: ``"<level> <title>"``, e.g. ``"## Step 1 — loading"``.
    The level (``#`` prefix) stays in the string to preserve hierarchy
    without additional structure.
    """
    headings: list[str] = []
    for cell in cells:
        if cell.cell_type != "markdown":
            continue
        for line in cell.source.splitlines():
            match = _RE_MD_HEADING.match(line.strip())
            if match:
                level, title = match.group(1), match.group(2)
                headings.append(f"{level} {title}")
    return headings
