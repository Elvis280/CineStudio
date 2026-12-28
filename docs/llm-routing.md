# Multi-Provider LLM Routing (Milestone 3.1)

RepoSketch supports task-based multi-provider LLM routing configured via `config/llm_providers.yaml` without changing Python source code.

## Initial Task Routing

| Task | Primary Provider | Default Model | Fallbacks |
| --- | --- | --- | --- |
| `chapter_planning` | `groq` | `openai/gpt-oss-20b` | `gemini` |
| `scriptwriting` | `gemini` | `gemini-2.5-flash` (overridable via `GEMINI_MODEL`) | `groq` |
| `visual_direction` | `groq` | `openai/gpt-oss-20b` | `gemini` |

`scriptwriting` and `visual_direction` are intentionally executed as separate requests so they can target different providers and models.

## Provider Adapters

All HTTP adapters share `OpenAICompatibleProvider` (`backend/intelligence/providers/openai_compatible.py`):
- **Groq (`groq_provider.py`):** `https://api.groq.com/openai/v1`, key from `GROQ_API_KEY`, strict JSON Schema mode (`strict: true` with recursive `additionalProperties: false`), `reasoning_effort` support.
- **Google Gemini (`gemini_provider.py`):** `https://generativelanguage.googleapis.com/v1beta/openai`, key from `GEMINI_API_KEY`, model from `GEMINI_MODEL` (default `gemini-2.5-flash`), non-strict `json_schema` mode.
- **Local OpenAI-compatible (`openai_compatible`):** Disabled by default in YAML; compatible with Ollama, vLLM, and LM Studio.

## Rate Limiting, Fallback, and Error Handling

- Each provider has an independent sliding-window RPM/TPM rate limiter and cooldown timer (`backend/intelligence/rate_limiter.py`).
- Errors are classified into `rate_limit`, `timeout`, `transient`, `auth`, `bad_request`, `unsupported_parameter`, `validation`, `budget_exhausted`, and `config` (`backend/intelligence/retry_policy.py`).
- Bounded retries use exponential backoff with jitter and honor `Retry-After` headers (long cooldowns fail fast to trigger fallback).
- If a provider rejects `json_schema` as an unsupported parameter, the adapter downgrades once to `json_object` while still validating output with Pydantic.
- **No silent fallback to mock or unconfigured paid providers.** If all providers fail, partial generation state and checkpoints are persisted and an actionable error is returned.

## Token Accounting

`UsageTracker` (`backend/intelligence/usage_tracker.py`) reserves estimated tokens before each call and reconciles with reported provider usage afterward:
- Stores per-request records in SQLite (`llm_usage_records`) with `generation_id`, `chapter_id`, `task_type`, `provider`, `model`, `input_tokens`, `output_tokens`, `reasoning_tokens`, `total_tokens`, `usage_source` (`reported` vs `estimated`), `latency_ms`, `retry_count`, `status`, and `error_category`.
- Avoids double-counting `reasoning_tokens` when already included in `total_tokens`.
- Secret patterns (`Bearer ...`, `gsk_...`, `AIza...`, `sk-...`, `ghp_...`) are redacted before logging or persisting error messages.

## Checkpoints & Recovery

`CheckpointManager` (`backend/intelligence/checkpoint_manager.py`) persists successful artifacts independently in `generation_checkpoints`:
- `chapter_plan`
- `narration` (per scene)
- `scene` (visual direction + narration)

Call `POST /api/storyboards/{storyboard_id}/resume` to continue an interrupted or partial run without re-calling completed stages.

## Free-Tier Limitations

- Free-tier RPM/TPM/RPD limits are enforced per organization (Groq) or per project (Gemini).
- RepoSketch never rotates API keys or accounts to evade provider limits.
