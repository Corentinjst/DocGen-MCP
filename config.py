"""Global configuration for DocGen MCP.

Loads environment variables (from `.env` or the system environment)
via `pydantic-settings` and exposes a single `settings` instance
usable throughout the project.

Thanks to `litellm`, switching LLM provider requires no code change:
just update `LLM_MODEL`, `LLM_API_KEY` and optionally `LLM_BASE_URL`
in the `.env`.
"""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Absolute path to the `.env` file co-located with this file — needed
# when DocGen MCP is launched from a different directory (e.g. Claude Code,
# which starts the server from the `cwd` of the target project).
_ENV_FILE = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    """DocGen MCP configuration settings."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ── LLM provider (provider-agnostic thanks to litellm) ──
    LLM_MODEL: str = "claude-sonnet-4-20250514"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str | None = None
    MAX_TOKENS: int = 4096

    # ── Output ──
    OUTPUT_DIR: str = "./output"
    DEFAULT_FORMAT: Literal["markdown", "html"] = "markdown"
    DEFAULT_LANGUAGE: Literal["fr", "en"] = "fr"


settings = Settings()
