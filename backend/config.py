"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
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
    """Immutable runtime settings for the RepoSketch backend."""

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

    # Milestone 2: GitDiagram & Knowledge Graph settings
    gitdiagram_provider: str = "auto"  # auto | mcp | markdown | disabled
    gitdiagram_base_url: str = "https://gitdiagram.com"
    gitdiagram_mcp_url: str = "https://gitdiagram.com/mcp"
    gitdiagram_timeout_seconds: float = 20.0
    max_architecture_response_bytes: int = 1_048_576
    max_graph_nodes: int = 5_000
    max_graph_edges: int = 15_000
    max_subgraph_depth: int = 2
    semantic_max_files: int = 30
    semantic_max_file_bytes: int = 128_000
    semantic_max_bytes: int = 1_000_000
    semantic_max_seconds: float = 20.0
    semantic_max_depth: int = 5
    semantic_max_flow_nodes: int = 30

    # Milestone 3 & 3.1: Storytelling & Multi-Provider LLM Routing settings
    llm_provider: str = "disabled"  # router | disabled
    llm_router_config: Path = Path("config/llm_providers.yaml")
    groq_api_key: str | None = field(default=None, repr=False)
    gemini_api_key: str | None = field(default=None, repr=False)
    byok_active: bool = False
    gemini_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    max_context_tokens: int = 12_000
    max_source_files_per_generation: int = 8
    max_llm_calls_per_generation: int | None = None
    max_total_tokens_per_generation: int = 60_000

    # Milestone 5: Audio Synthesis & Synchronization settings
    audio_provider: str = "edge_tts"  # edge_tts | disabled
    gemini_tts_free_tier: bool = False
    gemini_tts_whisper_python: str | None = None
    gemini_tts_whisper_model: str | None = None
    audio_cache_dir: Path = Path("data/audio_cache")

    # Milestone 7: Application Discovery & Secure Screenshot Capture settings
    screenshot_cache_dir: Path = Path("data/screenshots")
    screenshot_timeout_seconds: float = 20.0
    screenshot_max_age_hours: float = 24.0
    # Milestone 8: Fail-closed egress policy for arbitrary user-supplied URL capture
    allow_arbitrary_public_capture: bool = False
    egress_proxy_verified: bool = False
    access_token: str | None = None
    secure_session_cookie: bool = False
    serve_frontend: bool = False
    public_deployment: bool = False
    local_docker_workspace: bool = False
    free_tier_confirmed: bool = False
    worker_url: str | None = None
    internal_token: str | None = field(default=None, repr=False)

    @property
    def is_github_authenticated(self) -> bool:
        return bool(self.github_token and self.github_token.strip())

    @property
    def is_llm_configured(self) -> bool:
        if self.llm_provider == "mock":
            return True
        if self.llm_provider == "openai_compatible":
            return bool(self.llm_base_url and self.llm_model)
        if self.llm_provider == "router":
            return bool(self.groq_api_key or self.gemini_api_key or (self.llm_base_url and self.llm_model))
        return False


def get_settings() -> Settings:
    """Load settings from the current process environment."""
    token = os.getenv("GITHUB_TOKEN")
    token = token.strip() if token and token.strip() else None

    db_path = Path(os.getenv("DATABASE_PATH", "data/reposketch.db").strip() or "data/reposketch.db")

    provider = os.getenv("GITDIAGRAM_PROVIDER", "auto").strip().lower() or "auto"
    if provider not in {"auto", "mcp", "markdown", "disabled"}:
        provider = "auto"

    llm_provider = os.getenv("LLM_PROVIDER", "disabled").strip().lower() or "disabled"
    if llm_provider not in {"router", "disabled"}:
        llm_provider = "disabled"

    router_config = Path(
        os.getenv("LLM_ROUTER_CONFIG", "config/llm_providers.yaml").strip()
        or "config/llm_providers.yaml"
    )
    groq_api_key = os.getenv("GROQ_API_KEY")
    groq_api_key = groq_api_key.strip() if groq_api_key and groq_api_key.strip() else None

    gemini_api_key = os.getenv("GEMINI_API_KEY")
    gemini_api_key = gemini_api_key.strip() if gemini_api_key and gemini_api_key.strip() else None

    gemini_model = os.getenv("GEMINI_MODEL")
    gemini_model = gemini_model.strip() if gemini_model and gemini_model.strip() else None

    llm_base_url = os.getenv("LLM_BASE_URL")
    llm_base_url = llm_base_url.strip().rstrip("/") if llm_base_url and llm_base_url.strip() else None

    llm_api_key = os.getenv("LLM_API_KEY")
    llm_api_key = llm_api_key.strip() if llm_api_key and llm_api_key.strip() else None

    llm_model = os.getenv("LLM_MODEL")
    llm_model = llm_model.strip() if llm_model and llm_model.strip() else None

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
        gitdiagram_provider=provider,
        gitdiagram_base_url=os.getenv("GITDIAGRAM_BASE_URL", "https://gitdiagram.com").strip().rstrip("/"),
        gitdiagram_mcp_url=os.getenv("GITDIAGRAM_MCP_URL", "https://gitdiagram.com/mcp").strip(),
        gitdiagram_timeout_seconds=_parse_float_env("GITDIAGRAM_TIMEOUT_SECONDS", 20.0, minimum=1.0),
        max_architecture_response_bytes=_parse_int_env("MAX_ARCHITECTURE_RESPONSE_BYTES", 1_048_576, minimum=1024),
        max_graph_nodes=_parse_int_env("MAX_GRAPH_NODES", 5_000, minimum=10),
        max_graph_edges=_parse_int_env("MAX_GRAPH_EDGES", 15_000, minimum=10),
        max_subgraph_depth=_parse_int_env("MAX_SUBGRAPH_DEPTH", 2, minimum=1),
        semantic_max_files=_parse_int_env("SEMANTIC_MAX_FILES", 30),
        semantic_max_file_bytes=_parse_int_env("SEMANTIC_MAX_FILE_BYTES", 128_000),
        semantic_max_bytes=_parse_int_env("SEMANTIC_MAX_BYTES", 1_000_000),
        semantic_max_seconds=_parse_float_env("SEMANTIC_MAX_SECONDS", 20.0),
        semantic_max_depth=_parse_int_env("SEMANTIC_MAX_DEPTH", 5),
        semantic_max_flow_nodes=_parse_int_env("SEMANTIC_MAX_FLOW_NODES", 30),
        llm_provider=llm_provider,
        llm_router_config=router_config,
        groq_api_key=groq_api_key,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        llm_base_url=llm_base_url,
        llm_api_key=llm_api_key,
        llm_model=llm_model,
        llm_timeout_seconds=_parse_float_env("LLM_TIMEOUT_SECONDS", 60.0, minimum=1.0),
        llm_max_retries=_parse_int_env("LLM_MAX_RETRIES", 2, minimum=0),
        max_context_tokens=_parse_int_env("MAX_CONTEXT_TOKENS", 12_000, minimum=500),
        max_source_files_per_generation=_parse_int_env("MAX_SOURCE_FILES_PER_GENERATION", 8, minimum=1),
        max_llm_calls_per_generation=None,  # No global request count; provider quotas still apply.
        max_total_tokens_per_generation=_parse_int_env("MAX_TOTAL_TOKENS_PER_GENERATION", 60_000, minimum=500),
        audio_provider=(os.getenv("AUDIO_PROVIDER", "edge_tts").strip().lower() or "edge_tts"),
        gemini_tts_free_tier=os.getenv("GEMINI_TTS_FREE_TIER", "false").strip().lower() in {"1", "true", "yes"},
        gemini_tts_whisper_python=os.getenv("GEMINI_TTS_WHISPER_PYTHON") or None,
        gemini_tts_whisper_model=os.getenv("GEMINI_TTS_WHISPER_MODEL") or None,
        audio_cache_dir=Path(os.getenv("AUDIO_CACHE_DIR", "data/audio_cache").strip() or "data/audio_cache"),
        screenshot_cache_dir=Path(os.getenv("SCREENSHOT_CACHE_DIR", "data/screenshots").strip() or "data/screenshots"),
        screenshot_timeout_seconds=_parse_float_env("SCREENSHOT_TIMEOUT_SECONDS", 20.0, minimum=2.0),
        screenshot_max_age_hours=_parse_float_env("SCREENSHOT_MAX_AGE_HOURS", 24.0, minimum=0.0),
        allow_arbitrary_public_capture=os.getenv("ALLOW_ARBITRARY_PUBLIC_CAPTURE", "false").strip().lower() in {"1", "true", "yes"},
        egress_proxy_verified=os.getenv("EGRESS_PROXY_VERIFIED", "false").strip().lower() in {"1", "true", "yes"},
        access_token=os.getenv("REPOSKETCH_ACCESS_TOKEN") or None,
        secure_session_cookie=os.getenv("REPOSKETCH_SECURE_COOKIE","false").lower() in {"1","true","yes"},
        serve_frontend=os.getenv("REPOSKETCH_SERVE_FRONTEND","false").lower() in {"1","true","yes"},
        public_deployment=os.getenv("REPOSKETCH_PUBLIC_DEPLOYMENT","false").lower() in {"1","true","yes"},
        local_docker_workspace=os.getenv("REPOSKETCH_LOCAL_DOCKER","false").lower() in {"1","true","yes"},
        free_tier_confirmed=os.getenv("REPOSKETCH_FREE_TIER_CONFIRMED","false").lower() in {"1","true","yes"},
        worker_url=(os.getenv("REPOSKETCH_WORKER_URL", "").strip().rstrip("/") or None),
        internal_token=(os.getenv("REPOSKETCH_INTERNAL_TOKEN", "").strip() or None),
    )
