"""LLM prompt construction and unique ``litellm`` call point.

This module centralises:

1. The system prompt definition and the expected JSON output schema.
2. The full prompt construction (``build_prompt``) from parsed files
   and template configuration.
3. The lightweight prompt (``build_preview_prompt``) for ``preview_doc``.
4. The unique LLM call function (``call_llm``), which goes through
   ``litellm.completion()`` — never through a provider-specific SDK
   (cf. CLAUDE.md).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from typing import Any

import litellm

from config import settings

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
# Errors
# ─────────────────────────────────────────────────────────────


class LLMOutputError(RuntimeError):
    """The LLM returned a response that cannot be parsed as JSON."""


# ─────────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────────


# Supported languages for documentation generation.
SUPPORTED_LANGUAGES = ("fr", "en")
DEFAULT_LANGUAGE = "fr"

# "To be completed" placeholder per language. It MUST exactly match the
# default value used in the template of the same language
# (cf. templates/doc_template[_en].md|html) so that the LLM and Jinja2
# rendering produce a coherent document with no FR/EN mixing.
PLACEHOLDER = {
    "fr": "[À COMPLÉTER]",
    "en": "[TO BE COMPLETED]",
}


# System prompt per language. The EN version carries the same factual content
# as the FR version but requests textual content to be written in English.
SYSTEM_PROMPTS = {
    "fr": (
        "Tu es un documentariste technique. Tu produis de la documentation "
        "factuelle pour des projets data (Python, SQL, notebooks). "
        "Tu rédiges tout le contenu textuel en français. "
        "Tu n'inventes JAMAIS d'information : si une donnée n'est pas présente "
        "dans le code fourni, écris exactement `[À COMPLÉTER]` à la place. "
        "Tu réponds toujours en JSON valide, sans commentaire ni texte hors du JSON. "
        "Tu proposes un `project.name` court et explicite, inféré du contenu des "
        "fichiers fournis ; si rien de pertinent ne se dégage, utilise `[À COMPLÉTER]`."
    ),
    "en": (
        "You are a technical writer. You produce factual documentation "
        "for data projects (Python, SQL, notebooks). "
        "You write all textual content in English. "
        "You NEVER invent information: if a piece of data is not present in the "
        "provided code, write exactly `[TO BE COMPLETED]` instead. "
        "You always answer with valid JSON, with no comment or text outside the JSON. "
        "You propose a short, explicit `project.name`, inferred from the content of "
        "the provided files; if nothing relevant stands out, use `[TO BE COMPLETED]`."
    ),
}


# Description of the expected JSON shape — keys correspond to section names in
# templates/template_config.yaml and to the context expected by the Jinja2
# templates (cf. header of templates/doc_template.html). JSON keys remain in
# English in both languages (template variables); only the textual content
# changes language.
JSON_SCHEMA_DESCRIPTIONS = {
    "fr": """\
Tu dois répondre en JSON valide selon le schéma suivant. Les clés sont en
anglais (elles servent de variables de template) mais le contenu textuel
est en français.

{
  "project": {
    "name": "Nom court du projet, inféré du contenu",
    "description": "1 à 3 phrases en français résumant le projet",
    "type": "etl | analyse | notebook"
  },
  "source_tables": [
    {
      "name": "schema.table",
      "role": "Rôle de cette table dans le projet (1 phrase)",
      "columns": [
        {"name": "colonne", "type": "type SQL/pandas si connu, sinon [À COMPLÉTER]",
         "used_for": "à quoi sert cette colonne dans le pipeline"}
      ],
      "filters": ["clause WHERE textuelle telle qu'observée dans le code"]
    }
  ],
  "output_tables": [
    {
      "name": "schema.table",
      "description": "Que représente cette table de sortie",
      "columns": [
        {"name": "colonne", "type": "type", "rule": "règle de calcul / transformation"}
      ]
    }
  ],
  "transformations": [
    {
      "step_name": "Nom court de l'étape",
      "description": "Description en langage naturel",
      "pseudocode": "Pseudocode lisible illustrant l'étape (SQL ou Python simplifié)"
    }
  ],
  "dependencies": [
    {
      "source_file": "nom_du_fichier.py",
      "consumes": ["table_source_1", "table_source_2"],
      "produces": ["table_output_1"]
    }
  ],
  "glossary": [
    {"term": "Terme métier", "definition": "Définition courte"}
  ],
  "limitations": [
    {"area": "Zone concernée", "note": "Ce que l'outil n'a pas pu inférer"}
  ]
}

Règles strictes :
- Ne renvoyer QUE le JSON, sans texte avant ni après.
- Ne jamais inventer : si une donnée manque, écrire `[À COMPLÉTER]`.
- Ne fournir que les sections présentes dans la liste des sections actives ci-dessous.
""",
    "en": """\
You must answer with valid JSON following the schema below. The keys are in
English (they are used as template variables) but the textual content must be
in English.

{
  "project": {
    "name": "Short project name, inferred from the content",
    "description": "1 to 3 sentences in English summarizing the project",
    "type": "etl | analyse | notebook"
  },
  "source_tables": [
    {
      "name": "schema.table",
      "role": "Role of this table in the project (1 sentence)",
      "columns": [
        {"name": "column", "type": "SQL/pandas type if known, otherwise [TO BE COMPLETED]",
         "used_for": "what this column is used for in the pipeline"}
      ],
      "filters": ["WHERE clause as observed in the code"]
    }
  ],
  "output_tables": [
    {
      "name": "schema.table",
      "description": "What this output table represents",
      "columns": [
        {"name": "column", "type": "type", "rule": "computation / transformation rule"}
      ]
    }
  ],
  "transformations": [
    {
      "step_name": "Short step name",
      "description": "Natural-language description",
      "pseudocode": "Readable pseudocode illustrating the step (simplified SQL or Python)"
    }
  ],
  "dependencies": [
    {
      "source_file": "file_name.py",
      "consumes": ["source_table_1", "source_table_2"],
      "produces": ["output_table_1"]
    }
  ],
  "glossary": [
    {"term": "Business term", "definition": "Short definition"}
  ],
  "limitations": [
    {"area": "Concerned area", "note": "What the tool could not infer"}
  ]
}

Strict rules:
- Return ONLY the JSON, with no text before or after.
- Never invent: if a piece of data is missing, write `[TO BE COMPLETED]`.
- Only provide the sections listed in the active sections list below.
""",
}


def _normalize_language(language: str | None) -> str:
    """Returns a supported language (``fr``/``en``), falling back to the default."""
    if language in SUPPORTED_LANGUAGES:
        return language  # type: ignore[return-value]
    return DEFAULT_LANGUAGE


# ─────────────────────────────────────────────────────────────
# Prompt construction
# ─────────────────────────────────────────────────────────────


def _serialize_parsed_file(parsed: Any) -> dict[str, Any]:
    """Serialises a parsed object (dataclass) to a dict for prompt injection."""
    if dataclasses.is_dataclass(parsed):
        return dataclasses.asdict(parsed)
    # Also allows passing already-serialised dicts.
    if isinstance(parsed, dict):
        return parsed
    raise TypeError(f"Type inattendu pour un parsed file : {type(parsed).__name__}")


def _enabled_sections(template_config: dict, project_type: str) -> list[str]:
    """Returns the names of active sections for a given ``project_type``."""
    return [
        section["name"]
        for section in template_config.get("sections", [])
        if project_type in section.get("project_types", [])
    ]


# User prompt structural labels, per language.
_PROMPT_LABELS = {
    "fr": {
        "project_type": "## Type de projet",
        "active_sections": "## Sections actives à produire (et uniquement celles-ci)",
        "extracted_content": "## Contenu extrait des fichiers",
        "file": "Fichier",
        "unknown": "<inconnu>",
        "output_format": "## Format de sortie attendu",
        "final_reminder": (
            "## Rappel final\nNe pas inventer. Utiliser `{placeholder}` partout "
            "où l'information manque. Répondre uniquement en JSON."
        ),
        "files_provided": "## Fichiers fournis (résumé)",
        "task": (
            "## Tâche\n"
            "Propose le plan de la documentation : pour chaque section que tu "
            "comptes inclure, donne 1 phrase de résumé de ce qu'elle contiendra. "
            "Ne génère PAS le contenu détaillé — uniquement le plan."
        ),
        "preview_output": (
            "## Format de sortie\n"
            '```\n{"plan": [{"section": "description", "summary": "..."}, ...]}\n```\n'
            "Réponds uniquement en JSON, sans texte autour."
        ),
    },
    "en": {
        "project_type": "## Project type",
        "active_sections": "## Active sections to produce (and only these)",
        "extracted_content": "## Content extracted from the files",
        "file": "File",
        "unknown": "<unknown>",
        "output_format": "## Expected output format",
        "final_reminder": (
            "## Final reminder\nDo not invent. Use `{placeholder}` everywhere "
            "information is missing. Answer with JSON only."
        ),
        "files_provided": "## Provided files (summary)",
        "task": (
            "## Task\n"
            "Propose the documentation outline: for each section you intend to "
            "include, give a 1-sentence summary of what it will contain. "
            "Do NOT generate the detailed content — only the outline."
        ),
        "preview_output": (
            "## Output format\n"
            '```\n{"plan": [{"section": "description", "summary": "..."}, ...]}\n```\n'
            "Answer with JSON only, without surrounding text."
        ),
    },
}


def build_prompt(
    parsed_files: list[Any],
    template_config: dict,
    project_type: str,
    language: str = DEFAULT_LANGUAGE,
) -> list[dict[str, str]]:
    """Builds the message list for ``litellm.completion``.

    Args:
        parsed_files: List of ``ParsedFile`` / ``ParsedSQLFile``
            / ``ParsedNotebook`` dataclasses produced by the parsers.
        template_config: Contents of ``templates/template_config.yaml`` loaded
            via ``yaml.safe_load``.
        project_type: ``"etl"``, ``"analyse"`` or ``"notebook"``.
        language: Content writing language (``"fr"`` or ``"en"``).

    Returns:
        List of OpenAI-format messages (``role`` + ``content``) ready to
        be passed to ``litellm.completion``.
    """
    language = _normalize_language(language)
    labels = _PROMPT_LABELS[language]
    sections = _enabled_sections(template_config, project_type)
    serialized = [_serialize_parsed_file(p) for p in parsed_files]

    user_blocks: list[str] = []
    user_blocks.append(f"{labels['project_type']}\n{project_type}")
    user_blocks.append(labels["active_sections"])
    user_blocks.append("\n".join(f"- {name}" for name in sections))
    user_blocks.append(labels["extracted_content"])
    for i, content in enumerate(serialized):
        user_blocks.append(
            f"### {labels['file']} {i + 1} — {content.get('file_name', labels['unknown'])}\n"
            f"```json\n{json.dumps(content, ensure_ascii=False, indent=2)}\n```"
        )
    user_blocks.append(labels["output_format"])
    user_blocks.append(JSON_SCHEMA_DESCRIPTIONS[language])
    user_blocks.append(labels["final_reminder"].format(placeholder=PLACEHOLDER[language]))

    return [
        {"role": "system", "content": SYSTEM_PROMPTS[language]},
        {"role": "user", "content": "\n\n".join(user_blocks)},
    ]


def build_preview_prompt(
    parsed_files: list[Any],
    project_type: str,
    language: str = DEFAULT_LANGUAGE,
) -> list[dict[str, str]]:
    """Lightweight prompt for ``preview_doc`` — no detailed content.

    Returns only the documentation outline (headings + 1 summary sentence)
    in JSON format ``{"plan": [{"section": ..., "summary": ...}]}``.
    """
    language = _normalize_language(language)
    labels = _PROMPT_LABELS[language]
    serialized = [_serialize_parsed_file(p) for p in parsed_files]
    summary = json.dumps(
        [
            {
                "file": s.get("file_name", labels["unknown"]),
                "kind": _file_kind(s),
            }
            for s in serialized
        ],
        ensure_ascii=False,
    )

    user_content = (
        f"{labels['project_type']}\n{project_type}\n\n"
        f"{labels['files_provided']}\n"
        f"{summary}\n\n"
        f"{labels['task']}\n\n"
        f"{labels['preview_output']}"
    )

    return [
        {"role": "system", "content": SYSTEM_PROMPTS[language]},
        {"role": "user", "content": user_content},
    ]


def _file_kind(serialized: dict) -> str:
    """Guesses the type of a parsed file from its keys."""
    if "cells" in serialized:
        return "notebook"
    if "source_tables" in serialized and "ctes" in serialized:
        return "sql"
    return "python"


# ─────────────────────────────────────────────────────────────
# LLM call — unique project call point (via litellm)
# ─────────────────────────────────────────────────────────────


def call_llm(
    messages: list[dict[str, str]],
    max_tokens: int | None = None,
) -> dict:
    """Calls the LLM via ``litellm.completion`` and returns the parsed JSON.

    Args:
        messages: List of messages in ``role`` / ``content`` format.
        max_tokens: Optional override for ``settings.MAX_TOKENS``.

    Returns:
        The dictionary from the JSON returned by the LLM.

    Raises:
        LLMOutputError: If the response contains no parsable JSON.
    """
    response = litellm.completion(
        model=settings.LLM_MODEL,
        messages=messages,
        api_key=settings.LLM_API_KEY or None,
        base_url=settings.LLM_BASE_URL or None,
        max_tokens=max_tokens or settings.MAX_TOKENS,
    )
    content = _extract_message_content(response)
    return _extract_json(content)


def _extract_message_content(response: Any) -> str:
    """Accesses ``choices[0].message.content`` regardless of the response format."""
    # litellm returns a pydantic-like object; we support both indexing and attr access.
    try:
        choice = response["choices"][0]
        message = choice["message"] if hasattr(choice, "__getitem__") else choice.message
        return message["content"] if hasattr(message, "__getitem__") else message.content
    except (KeyError, IndexError, AttributeError, TypeError) as exc:
        raise LLMOutputError(f"Réponse LLM inexploitable : {exc}") from exc


_RE_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def _extract_json(text: str) -> dict:
    """Extracts a JSON dict from potentially noisy text.

    Tries in order:
      1. Direct ``json.loads``.
      2. Extraction from a ``\\`\\`\\`json ... \\`\\`\\``` block.
      3. Slice between the first ``{`` and the last ``}``.

    Raises ``LLMOutputError`` if nothing is parsable.
    """
    text = text.strip()

    # 1. Direct.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. ```json ... ``` block.
    match = _RE_JSON_BLOCK.search(text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 3. Slice first { → last }.
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last != -1 and last > first:
        try:
            return json.loads(text[first : last + 1])
        except json.JSONDecodeError:
            pass

    raise LLMOutputError("Aucun JSON parsable trouvé dans la réponse du LLM.")
