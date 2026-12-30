"""Translate technical failures into safe, actionable generation errors."""
from __future__ import annotations

import errno
import json
import logging
import sqlite3
import subprocess

import httpx
from pydantic import ValidationError

from backend.audio.provider import TTSProviderError
from backend.architecture.provider import ArchitectureProviderError, ArchitectureRateLimitError, ArchitectureResponseError
from backend.ingestion.url_parser import InvalidGitHubURLError
from backend.ingestion.github_client import GitHubNotFoundError, GitHubPrivateRepositoryError, GitHubRateLimitError, GitHubUpstreamError
from backend.intelligence.provider import LLMProviderError
from backend.intelligence.retry_policy import ErrorCategory
from backend.models.video_job import GenerationError, JobStatus, StageName, StageStatus

logger = logging.getLogger(__name__)


def describe_failure(stage: str, exc: Exception) -> GenerationError:
    """Use typed exceptions, not arbitrary provider response text, for UI messages."""
    def error(code, message, hint, retryable=True):
        return GenerationError(stage=stage, error_type=code, message=message,
                               hint=hint, retryable=retryable)

    if isinstance(exc, LLMProviderError):
        if exc.category == ErrorCategory.BUDGET_EXHAUSTED:
            return error("BudgetExhausted", "This video's token budget has been exhausted.",
                         "The completed stages are saved. Increase the local token budget in config/llm_providers.yaml, then resume.")
        if exc.category == ErrorCategory.RATE_LIMIT:
            return error("RateLimitPaused", "The available free AI provider quota is temporarily exhausted.",
                         "Wait for the provider quota to reset, then resume this job.")
        if exc.category in {ErrorCategory.AUTH, ErrorCategory.CONFIG}:
            return error("ProviderConfiguration", "No usable AI provider is configured for this step.",
                         "Check your Groq and Gemini keys and free-tier access in Settings, then resume.")
        if exc.category in {ErrorCategory.VALIDATION, ErrorCategory.BAD_REQUEST, ErrorCategory.UNSUPPORTED_PARAMETER}:
            return error("ProviderOutputInvalid", "The AI provider could not produce valid structured data.",
                         "Resume to retry the failed step. Completed steps are preserved.")
        if exc.category in {ErrorCategory.TRANSIENT, ErrorCategory.TIMEOUT}:
            return error("ProviderUnavailable", "The AI provider is temporarily overloaded or unavailable.",
                         "Wait briefly, then resume from the saved checkpoint. Add another free provider key in Settings if available.")
        return error("ProviderUnavailable", "The AI providers could not complete this step.",
                     "Check your connection and provider availability, then resume.")

    if isinstance(exc, InvalidGitHubURLError):
        return error("InvalidRepositoryURL", "Enter a valid public GitHub repository URL.",
                     "Use https://github.com/owner/repository, then create a new job.", False)
    if isinstance(exc, ArchitectureRateLimitError):
        return error("RateLimitPaused", "GitDiagram is temporarily rate limiting requests.",
                     "Wait for the limit to reset, then resume.")
    if isinstance(exc, ArchitectureResponseError):
        return error("DiagramInvalid", "GitDiagram did not return a usable architecture diagram.",
                     "Open GitDiagram, check its saved diagram, then resume.")
    if isinstance(exc, ArchitectureProviderError):
        return error("DiagramUnavailable", "The GitDiagram service is temporarily unavailable.",
                     "Try again shortly. Repository indexing is saved; no substitute diagram is used.")
    if isinstance(exc, GitHubNotFoundError):
        return error("RepositoryNotFound", "GitHub could not find the repository or requested revision.",
                     "Check the exact URL and ensure the repository is public, then start a new job.", False)
    if isinstance(exc, GitHubRateLimitError):
        return error("RateLimitPaused", "GitHub's API rate limit has been reached.",
                     "Wait for the GitHub limit to reset, then resume.")
    if isinstance(exc, GitHubPrivateRepositoryError):
        return error("RepositoryPrivate", "RepoSketch accepts public GitHub repositories only.",
                     "Use a public repository URL to start a new job.", False)
    if isinstance(exc, GitHubUpstreamError):
        if exc.status_code in {401, 403}:
            return error("GitHubAccess", "GitHub refused access to this repository.",
                         "Check the repository is public and GITHUB_TOKEN is valid, then resume.")
        return error("GitHubUnavailable", "GitHub could not return repository data.",
                     "Check your internet connection and GitHub availability, then resume.")

    if isinstance(exc, TTSProviderError):
        if exc.category == "edge_voice_unavailable":
            return error("EdgeVoiceUnavailable", "The selected Edge TTS voice stopped returning complete audio.",
                         "Resume to retry missing scenes when the voice is available. No paid voice is substituted.")
        if exc.category == "edge_timeout":
            return error("EdgeSpeechTimeout", "Edge TTS timed out while generating narration.",
                         "Previously synthesized scenes are saved. Resume to retry only missing audio.")
        if exc.category == "edge_access_denied":
            return error("EdgeSpeechAccess", "Edge TTS refused access to its speech service.",
                         "Retry later. RepoSketch does not bypass access restrictions or substitute a paid voice.")
        if exc.category == "edge_network":
            return error("EdgeSpeechNetwork", "The Edge TTS connection was interrupted.",
                         "Check your internet connection and resume. Completed speech scenes are saved.")
        if exc.category == "edge_alignment":
            return error("EdgeWordTiming", "Edge TTS returned speech without word-level timings.",
                         "Resume to retry the incomplete scene and preserve subtitle and lip-sync quality.")
        if exc.category == "quota_exhausted":
            return error("RateLimitPaused", "The free narration quota has been reached.",
                         "Wait for the quota to reset, then resume with the same voice. For a different voice, create a new job.")
        if exc.category == "alignment_failed":
            return error("AudioAlignmentFailure", "The local Whisper alignment did not match the narration.",
                         "Check the multilingual Whisper model and Python environment. Resume to align saved speech again.")
        if exc.category in {"network_error", "provider_error"}:
            return error("AudioProviderUnavailable", "The selected speech provider is temporarily unavailable.",
                         "Retry later from saved scenes. RepoSketch never substitutes a paid or different voice.")
        if exc.category in {"empty_audio", "invalid_audio"}:
            return error("AudioResponseInvalid", "The speech provider returned missing or invalid audio.",
                         "Resume to retry the incomplete audio batch; previously valid scenes are saved.")
        if exc.category == "invalid_input":
            return error("AudioInputInvalid", "The narration text or selected voice could not be processed.",
                         "Check the storyboard and voice selection before starting another job.", False)
        if exc.category in {"missing_configuration", "missing_dependency", "authentication"}:
            return error("AudioConfiguration", "The selected narration voice or local speech dependency is unavailable.",
                         "Check your voice API key, free-tier configuration and local speech dependencies, then resume.")
        return error("AudioFailure", "Narration synthesis or word alignment failed.",
                     "Check the speech provider and local alignment setup, then resume. No paid voice is substituted.")

    if isinstance(exc, (json.JSONDecodeError, ValidationError)):
        return error("InvalidCheckpoint", "Saved or generated data could not be validated.",
                     "Keep the existing job for diagnosis. Correct the invalid data or start a new job.", False)
    if isinstance(exc, sqlite3.Error):
        return error("DatabaseUnavailable", "The local job database is unavailable.",
                     "Check database permissions and whether the disk is full; restart RepoSketch if needed.")
    if isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EACCES, errno.EPERM}:
        return error("StorageUnavailable", "RepoSketch cannot write the required files.",
                     "Free disk space or correct output-folder permissions, then resume.")
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, subprocess.TimeoutExpired)):
        return error("TimedOut", "The current step timed out.",
                     "Check your connection or rendering resources, then resume.")
    if isinstance(exc, httpx.RequestError):
        return error("NetworkUnavailable", "A network request failed.",
                     "Check your internet connection, then resume.")
    if stage == StageName.AUDIO_SYNTHESIS.value:
        return error("AudioProcessingFailure", "The local narration or audio processing step failed.",
                     "Check FFmpeg, the selected speech provider and available disk space. Resume to reuse existing audio.")
    if stage == StageName.REPOSITORY_INTELLIGENCE.value:
        return error("ArchitectureFailure", "The architecture or knowledge graph could not be prepared.",
                     "Check GitDiagram availability and the local Node.js diagram renderer, then resume.")
    if stage == StageName.EVIDENCE_RETRIEVAL.value:
        return error("EvidenceFailure", "RepoSketch could not prepare source evidence.",
                     "Check repository availability and local storage, then resume.")
    if stage in {StageName.EDUCATIONAL_PLANNING.value, StageName.CHAPTER_GENERATION.value}:
        return error("StoryboardFailure", "The explanation could not be assembled from the available evidence.",
                     "Check provider settings and resume the saved job. If it repeats, inspect the local backend log.")
    if stage == StageName.TIMELINE_COMPILATION.value:
        return error("TimelineFailure", "The narration could not be synchronized with captions and visual scenes.",
                     "Resume to rebuild the timeline from saved audio. If it repeats, review the saved storyboard.")
    if stage in {StageName.COMPOSITION_GENERATION.value, StageName.HYPERFRAMES_RENDERING.value}:
        return error("RenderFailure", "A local animation or rendering step failed.",
                     "Check Node.js, HyperFrames, FFmpeg and available disk space, then resume.")
    if stage == StageName.FINAL_VERIFICATION.value:
        return error("MediaVerificationFailure", "The final MP4 did not pass its media or visual checks.",
                     "The output is not marked complete. Resume to rebuild the render from saved narration and scenes.")
    if stage == StageName.QUALITY_EVALUATION.value:
        return error("QualityFailure", "The video did not pass its required quality checks.",
                     "Review the job's quality report before generating again.", False)
    return error("UnexpectedFailure", "RepoSketch could not complete this step.",
                 "Resume from the last saved checkpoint. If it recurs, inspect the local backend log.")



def public_error(error: GenerationError | None) -> GenerationError | None:
    """Present older persisted failures without exposing raw provider bodies."""
    if error is None:
        return error
    if error.error_type == "BudgetExhausted":
        return error.model_copy(update={"retryable": True, "hint": "Increase the local token budget in config/llm_providers.yaml, then resume from saved checkpoints."})
    if error.hint:
        return error
    old = error.message.lower()
    if error.error_type == "BudgetExhausted":
        exc = LLMProviderError("", category=ErrorCategory.BUDGET_EXHAUSTED)
    elif error.error_type == "RateLimitPaused":
        exc = LLMProviderError("", category=ErrorCategory.RATE_LIMIT)
    elif "json_validate_failed" in old or "failed to validate json" in old:
        exc = LLMProviderError("", category=ErrorCategory.VALIDATION)
    elif error.error_type == "GitHubNotFoundError":
        exc = GitHubNotFoundError("")
    else:
        exc = RuntimeError()
    safe = describe_failure(error.stage, exc)
    return safe.model_copy(update={"occurred_at": error.occurred_at,
                                   "retryable": error.retryable and safe.retryable})


def record_job_failure(database, job, exc: Exception) -> None:
    stage = job.current_stage or StageName.REPOSITORY_INGESTION
    error = describe_failure(stage.value, exc)
    latest = database.get_video_job(job.job_id)
    cancelled = latest is not None and latest.status == JobStatus.CANCELLED
    job.status = JobStatus.CANCELLED if cancelled else (
        JobStatus.PAUSED if error.error_type in {"RateLimitPaused", "BudgetExhausted", "ProviderConfiguration", "AudioConfiguration", "ProviderUnavailable", "DiagramUnavailable", "DiagramInvalid", "AudioProviderUnavailable", "AudioAlignmentFailure"}
        else JobStatus.FAILED
    )
    job.error = None if cancelled else error
    job.locked_by = None
    job.updated_at = error.occurred_at
    # Do not overwrite a completed checkpoint when failure happened during setup.
    for rec in database.get_job_stages(job.job_id):
        if rec.stage == stage and rec.status not in {StageStatus.COMPLETED, StageStatus.COMPLETED_WITH_WARNINGS, StageStatus.SKIPPED}:
            rec.status = StageStatus.CANCELLED if cancelled else StageStatus.FAILED
            rec.completed_at = error.occurred_at
            rec.error = None if cancelled else error.message
            database.save_job_stage(rec)
            break
    if not cancelled and error.error_type == "MediaVerificationFailure":
        # A broken or blank MP4 is not a valid rendering checkpoint. Preserve earlier work.
        for rec in database.get_job_stages(job.job_id):
            if rec.stage == StageName.HYPERFRAMES_RENDERING:
                rec.status = StageStatus.PENDING
                rec.completed_at = None
                rec.error = None
                database.save_job_stage(rec)
                break
    database.save_video_job(job)
    logger.warning("Job %s failed at %s: %s (%s)", job.job_id, stage.value,
                   error.error_type, type(exc).__name__)
