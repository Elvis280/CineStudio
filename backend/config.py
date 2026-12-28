"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _parse_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


def _parse_float_env(name: str, default: float, minimum: float = 0.5) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the ingestion backend."""

    github_token: str | None
    database_path: Path
    max_index_files: int
    max_file_size_bytes: int
    max_total_download_bytes: int
    github_api_base_url: str = "https://api.github.com"
    request_timeout_seconds: float = 20.0
    max_retries: int = 3
    max_subtree_requests: int = 50
    max_manifest_downloads: int = 40
    max_source_probes: int = 15

    @property
    def is_github_authenticated(self) -> bool:
        return bool(self.github_token and self.github_token.strip())


def get_settings() -> Settings:
    """Load settings from the current process environment."""
    token = os.getenv("GITHUB_TOKEN")
    token = token.strip() if token and token.strip() else None

    db_path = Path(os.getenv("DATABASE_PATH", "data/reposketch.db").strip() or "data/reposketch.db")

    return Settings(
        github_token=token,
        database_path=db_path,
        max_index_files=_parse_int_env("MAX_INDEX_FILES", 50_000, minimum=1),
        max_file_size_bytes=_parse_int_env("MAX_FILE_SIZE_BYTES", 262_144, minimum=1),
        max_total_download_bytes=_parse_int_env("MAX_TOTAL_DOWNLOAD_BYTES", 10_485_760, minimum=1),
        request_timeout_seconds=_parse_float_env("REQUEST_TIMEOUT_SECONDS", 20.0, minimum=1.0),
        max_retries=_parse_int_env("MAX_RETRIES", 3, minimum=0),
        max_subtree_requests=_parse_int_env("MAX_SUBTREE_REQUESTS", 50, minimum=1),
        max_manifest_downloads=_parse_int_env("MAX_MANIFEST_DOWNLOADS", 40, minimum=1),
        max_source_probes=_parse_int_env("MAX_SOURCE_PROBES", 15, minimum=0),
    )
