"""Complete 11-stage resumable end-to-end repository video orchestration pipeline (Milestone 9).

Connects existing RepoSketch engines without duplicating them:
- Ingestion: url_parser + RepositoryService
- Architecture & Graph: ArchitectureService + KnowledgeGraphBuilder
- Source evidence: pinned excerpts and static semantic analysis
- Storytelling: LLMRouter (global plan -> chapter-by-chapter writing) + evaluate_storyboard_quality
- Audio & Sync: EdgeTTSProvider + PronunciationNormalizer + project_timings_to_original_text + FFprobe
- Composition & Render: Node.js CompositionBuilder.js + HyperFrames CLI + FFprobe final verification
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.architecture.architecture_service import ArchitectureService, diagram_ready
from backend.audio.audio_processor import probe_media_streams
from backend.audio.edge_tts_provider import EdgeTTSProvider
from backend.audio.narration_cleaner import strip_inline_evidence_markers, truncate_summary_safely
from backend.audio.provider import AudioProvider
from backend.audio.subtitles import format_srt, format_vtt
from backend.config import Settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.ingestion.url_parser import parse_github_url
from backend.ingestion.github_client import GitHubClient, GitHubClientError, GitHubPrivateRepositoryError, GitHubUpstreamError
from backend.intelligence.semantic_parsers import language_for
from backend.intelligence.learning_objectives import plan_educational_objectives, select_adaptive_chapters
from backend.intelligence.semantic_analysis import analyze_profile, semantic_context
from backend.intelligence.semantic_shots import build_graph_shot, time_shots
from backend.intelligence.prompts import OVERVIEW_PLAN_PROMPT, chapter_narration_prompt, chapter_visual_prompt
from backend.intelligence.overview_schemas import _GlobalNarrativePlan, _ChapterNarrationDraft, _ChapterVisualPlan
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.provider import LLMNotConfiguredError
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.intelligence.repository_classifier import classify_repository
from backend.intelligence.router import LLMRouter
from backend.intelligence.source_excerpts import (
    build_source_excerpt,
    is_binary_or_generated,
)
from backend.orchestration.gitdiagram_planner import build_group_walkthroughs, draft_component_explanations, ensure_architecture_tour
from backend.orchestration.curriculum import draft_technology_explanations, enforce_overview_progression
from backend.orchestration.localization import localize_storyboard
from backend.intelligence.usage_tracker import UsageTracker
from backend.intelligence.visual_validator import validate_timeline_visuals, strip_legacy_director_text
from backend.models.narration import GEMINI_ACHIRD_VOICE
from backend.models.repository import RepositoryProfile
from backend.models.architecture import ArchitectureArtifact
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    CharacterInstruction,
    NarrationSegment,
    SceneTemplate,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
    VisualBeat,
)
from backend.models.video_job import (
    STAGE_ORDER,
    GenerationError,
    GenerationManifest,
    JobStatus,
    StageExecutionResult,
    StageName,
    StageStatus,
    VideoArtifact,
    VideoGenerationJob,
    VideoGenerationProgress,
    VideoGenerationRequest,
)
from backend.orchestration.errors import public_error, record_job_failure
from backend.orchestration.render_bridge import build_composition_with_node
from backend.orchestration.media_stages import synthesize_audio, render_video
from backend.orchestration.render_bridge import read_render_progress
from backend.orchestration.frame_quality import inspect_rendered_frames
from backend.services.repository_service import RepositoryService
from backend.storage.database import RepositoryDatabase


logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_job_id(repo_url: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha256(f"{repo_url}:{time.time_ns()}".encode("utf-8")).hexdigest()[:8]
    return f"job_{ts}_{digest}"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    temporary.replace(path)


def _resolve_beat_time(beat: dict[str, Any], subtitles: list[dict[str, Any]], scene_dur: float, idx: int, total: int, words=None) -> float:
    import re
    def tokens(text):
        import unicodedata
        cleaned="".join(ch if unicodedata.category(ch)[0] in {"L","M","N"} else " " for ch in str(text).casefold())
        return cleaned.split()
    phrase=tokens(beat.get("trigger_phrase") or "")
    if phrase and words:
        seq=[]
        for w in words:
            seq.extend((x,float(w.get("start_seconds",0))) for x in tokens(w.get("word","")))
        for i in range(len(seq)-len(phrase)+1):
            if [x for x,_ in seq[i:i+len(phrase)]]==phrase:
                return round(max(.15,min(scene_dur-.35,seq[i][1])),3)
    if phrase and subtitles:
        for i,sub in enumerate(subtitles):
            span=tokens(" ".join(str(x.get("text") or "") for x in subtitles[i:i+3]))
            if any(span[j:j+len(phrase)]==phrase for j in range(len(span)-len(phrase)+1)):
                return round(max(.15,min(scene_dur-.35,float(sub.get("start_seconds") or 0))),3)
    ratio = beat.get("start_offset_ratio")
    if ratio is not None:
        return round(max(0.15, min(scene_dur - 0.35, scene_dur * float(ratio))), 3)
    return round(max(0.15, min(scene_dur - 0.35, scene_dur * ((idx + 0.15) / max(1, total)))), 3)


class VideoOrchestrationService:
    """Runs and resumes persistent 11-stage repository-to-MP4 jobs."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        jobs_root: Path | str = "outputs/jobs",
        audio_provider: AudioProvider | None = None,
        llm_router: LLMRouter | None = None,
        skip_render: bool = False,
        on_progress: Callable[[str], None] | None = None,
        source_fixture: Callable[[RepositoryProfile], list[dict]] | None = None,
        architecture_service: ArchitectureService | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.jobs_root = Path(jobs_root)
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self._audio_provider = audio_provider or EdgeTTSProvider()
        self._explicit_router = llm_router
        self._skip_render = skip_render
        self._on_progress = on_progress or (lambda msg: None)
        self._source_fixture = source_fixture
        self._architecture_service = architecture_service or ArchitectureService(settings, database)
        self._cancelled_jobs: set[str] = set()

    def _log(self, msg: str) -> None:
        self._on_progress(msg)

    def validate_narration_voice(self, voice: str) -> None:
        if voice == GEMINI_ACHIRD_VOICE and not (self.settings.gemini_tts_free_tier and self.settings.gemini_api_key):
            raise ValueError("Gemini Achird requires a confirmed free-tier Gemini API key.")

    def create_job(self, request: VideoGenerationRequest) -> VideoGenerationJob:
        self.validate_narration_voice(request.voice)
        identity = parse_github_url(request.repository_url)
        if request.video_type != 'overview':
            raise ValueError('This project generates repository overview videos only.')
        if request.character_style != 'stickman':
            raise ValueError('RepoSketch uses one procedural stickman presenter.')
        job_id = _safe_job_id(identity.canonical_url)
        job_dir = (self.jobs_root / job_id).resolve()
        job = VideoGenerationJob(
            job_id=job_id,
            repository_url=identity.canonical_url,
            owner=identity.owner,
            repo=identity.repo,
            commit_sha=request.commit_sha,
            credential_mode='byok' if self.settings.byok_active else 'server',
            character_style="stickman",
            voice=request.voice,
            narration_language=request.narration_language,
            status=JobStatus.QUEUED,
            output_dir=str(job_dir),
            request=request,
        )
        self.database.save_video_job(job)
        for st in STAGE_ORDER:
            self.database.save_job_stage(StageExecutionResult(job_id=job_id, stage=st))
        return job

    def request_cancel(self, job_id: str) -> VideoGenerationJob | None:
        job = self.database.get_video_job(job_id)
        if job is None or job.status in {JobStatus.COMPLETED,JobStatus.COMPLETED_WITH_WARNINGS,JobStatus.CANCELLED}:
            return job
        self._cancelled_jobs.add(job_id)
        job.status = JobStatus.CANCELLED
        job.error = None
        job.updated_at = _utc_now()
        self.database.save_video_job(job)
        return job

    def _is_cancelled(self, job_id: str) -> bool:
        if job_id in self._cancelled_jobs:
            return True
        j = self.database.get_video_job(job_id)
        return bool(j and j.status == JobStatus.CANCELLED)

    def get_progress(self, job_id: str) -> VideoGenerationProgress | None:
        job = self.database.get_video_job(job_id)
        if job is None:
            return None
        stages = self.database.get_job_stages(job_id)
        safe_error = public_error(job.error)
        for stage in stages:
            if stage.error:
                stage.error = safe_error.message if safe_error and safe_error.stage == stage.stage.value else "This step previously failed."
        done = sum(1 for s in stages if s.status in {StageStatus.COMPLETED, StageStatus.COMPLETED_WITH_WARNINGS, StageStatus.SKIPPED})
        running = next((s for s in stages if s.status == StageStatus.RUNNING and s.stage == job.current_stage), None)
        elapsed = max(0.0, (_utc_now() - running.started_at).total_seconds()) if running and running.started_at else None
        render_progress = (
            read_render_progress(Path(job.output_dir) / "composition" / "render.log", elapsed)
            if job.status == JobStatus.RUNNING and job.current_stage == StageName.HYPERFRAMES_RENDERING else None
        )
        return VideoGenerationProgress(
            job_id=job_id,
            status=job.status,
            current_stage=job.current_stage,
            completed_stages=done,
            total_stages=len(STAGE_ORDER),
            percent_complete=round((done / len(STAGE_ORDER)) * 100.0, 1),
            active_stage_elapsed_seconds=elapsed,
            render_progress=render_progress,
            diagram_url=(f"https://gitdiagram.com/{job.owner}/{job.repo}"
                         if job.status == JobStatus.PAUSED and safe_error and safe_error.error_type in {"DiagramRequired", "DiagramReady"} else None),
            diagram_preview_url=(f"/api/videos/jobs/{job.job_id}/diagram/preview"
                                 if job.status == JobStatus.PAUSED and safe_error and safe_error.error_type == "DiagramReady"
                                 and (Path(job.output_dir) / "architecture" / "preview.svg").is_file() else None),
            stages=stages,
            warnings=job.warnings,
            error=safe_error if job.status in {JobStatus.FAILED, JobStatus.PAUSED} else None,
        )

    def _get_router(self) -> LLMRouter:
        if self._explicit_router is not None:
            return self._explicit_router
        if self.settings.llm_provider != 'router':
            raise LLMNotConfiguredError('Configure a free model key in Settings before generating.')
        registry = ProviderRegistry.from_settings(self.settings)
        return LLMRouter(registry, database=self.database)

    async def run_job(self, job_id: str, *, worker_id: str = "inline") -> VideoGenerationJob:
        job = self.database.get_video_job(job_id)
        if job is None:
            raise LookupError(f"Video generation job '{job_id}' not found.")

        if job.status in {JobStatus.COMPLETED,JobStatus.COMPLETED_WITH_WARNINGS}:
            return job  # complete results remain playable
        if job.video_type != "overview" or job.character_style != "stickman" or (job.generation_fingerprint or "").startswith("revision:"):
            raise ValueError("This legacy job can still be viewed, but start a new overview to render again.")
        if job.credential_mode != ('byok' if self.settings.byok_active else 'server'):
            raise ValueError('Restore the job\'s original API credential mode before resuming.')
        if not self.database.claim_video_job(job_id, worker_id):
            latest = self.database.get_video_job(job_id)
            raise RuntimeError(f"Job '{job_id}' is already locked or cancelled (status={latest.status if latest else 'unknown'}).")

        # The DB claim does not mutate the pre-claim model. Keep subsequent
        # stage writes from reverting its status and releasing its worker lock.
        job.status = JobStatus.RUNNING
        job.locked_by = worker_id
        job.error = None
        job.updated_at = _utc_now()
        try:
            self.database.save_video_job(job)
            router_ref = self._get_router()
            t_pipeline = time.monotonic()
            job_dir = Path(job.output_dir)
            for sub in ("repository", "architecture", "evidence", "storyboard", "audio", "timeline", "composition", "previews", "video"):
                (job_dir / sub).mkdir(parents=True, exist_ok=True)

            stages_map = {s.stage: s for s in self.database.get_job_stages(job_id)}
            stage_timings: dict[str, float] = {}
            force = job.request.force_refresh and job.current_stage is None
            cfg_budgets = getattr(getattr(getattr(router_ref, "registry", None), "config", None), "budgets", None)
            tracker = UsageTracker(
                generation_id=job_id,
                max_total_tokens=cfg_budgets.max_total_tokens_per_generation if cfg_budgets else 100_000,
                max_requests=cfg_budgets.max_llm_calls_per_generation if cfg_budgets else None,
                state_path=job_dir / "storyboard" / "usage_ledger.json",
            )

            # Shared state populated across stages (or reloaded from stage checkpoints)
            profile: RepositoryProfile | None = None
            architecture = None
            kg = None
            classification = None
            excerpts: list[dict[str, Any]] = []
            evidence_map: dict[str, dict[str, Any]] = {}
            global_plan: _GlobalNarrativePlan | None = None
            storyboard: VideoStoryboard | None = None
            quality_before: dict[str, Any] = {}
            quality_after: dict[str, Any] = {}
            provider_used = ""
            model_used = ""
            is_mock = False
            scene_audio_records: list[dict[str, Any]] = []
            timeline_payload: dict[str, Any] = {}
            render_seconds = 0.0
            final_mp4 = job_dir / "video" / "final.mp4"

            def should_skip(st: StageName, check_path: Path | None = None) -> bool:
                if force:
                    return False
                rec = stages_map.get(st)
                if rec and rec.status in {StageStatus.COMPLETED, StageStatus.COMPLETED_WITH_WARNINGS}:
                    return check_path is None or check_path.exists()
                return False

            def mark_running(st: StageName) -> StageExecutionResult:
                if self._is_cancelled(job_id):
                    raise RuntimeError("Job cancelled.")
                rec = stages_map[st]
                rec.status = StageStatus.RUNNING
                rec.attempt_count += 1
                rec.started_at = _utc_now()
                rec.error = None
                job.current_stage = st
                job.updated_at = _utc_now()
                self.database.save_video_job(job)
                self.database.save_job_stage(rec)
                self._log(f"[{st.value}] starting...")
                return rec

            def mark_done(rec: StageExecutionResult, t0: float, *, status: StageStatus = StageStatus.COMPLETED, outputs: list[str] | None = None, warnings: list[str] | None = None, metrics: dict[str, Any] | None = None) -> None:
                rec.status = status
                rec.completed_at = _utc_now()
                if outputs:
                    rec.output_refs = outputs
                rec.warnings = list(dict.fromkeys([*rec.warnings, *(warnings or [])]))
                for warning in rec.warnings:
                    if warning not in job.warnings:
                        job.warnings.append(warning)
                    logger.warning("[%s/%s] %s", job.job_id, rec.stage.value, warning)
                if metrics:
                    rec.metrics = metrics
                dur = round(time.monotonic() - t0, 2)
                stage_timings[rec.stage.value] = dur
                rec.metrics["duration_seconds"] = dur
                self.database.save_job_stage(rec)
                self.database.save_video_job(job)
                self._log(f"[{rec.stage.value}] {status.value} ({dur:.2f}s)")

            # --------------------------------------------------------------
            # STAGE 1: Repository Ingestion
            # --------------------------------------------------------------
            p_profile = job_dir / "repository" / "profile.json"
            if should_skip(StageName.REPOSITORY_INGESTION, p_profile):
                profile = RepositoryProfile.model_validate_json(p_profile.read_text(encoding="utf-8"))
                self.database.save_profile(profile)
                self._log("[repository_ingestion] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.REPOSITORY_INGESTION)
                cached_p = self.database.get_latest_profile(job.owner, job.repo)
                if cached_p is not None and not force:
                    profile = cached_p
                else:
                    repo_svc = RepositoryService(self.settings, self.database)
                    profile = await repo_svc.index_repository(job.repository_url, force_refresh=force)
                job.commit_sha = profile.commit_sha
                _write_json(p_profile, profile.model_dump(mode="json"))
                mark_done(rec, t0, outputs=["repository/profile.json"], metrics={"commit_sha": profile.commit_sha, "files_indexed": len(profile.files)})

            if profile.metadata.is_private:
                raise GitHubPrivateRepositoryError()

            # --------------------------------------------------------------
            # STAGE 2: Repository Intelligence (classification + arch + KG)
            # --------------------------------------------------------------
            p_intel = job_dir / "architecture" / "intelligence.json"
            if should_skip(StageName.REPOSITORY_INTELLIGENCE, p_intel):
                intel = json.loads(p_intel.read_text(encoding="utf-8"))
                classification = classify_repository(profile)
                arch_path = job_dir / "architecture" / "architecture.json"
                architecture = ArchitectureArtifact.model_validate_json(arch_path.read_text(encoding="utf-8")) if intel.get("architecture_available") and arch_path.is_file() else None
                kg = self.database.get_latest_knowledge_graph(job.owner, job.repo, profile.commit_sha)
                graph_path = job_dir / "architecture" / "knowledge_graph.json"
                if kg is None and graph_path.is_file():
                    from backend.models.knowledge_graph import KnowledgeGraph
                    kg = KnowledgeGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
                    self.database.save_knowledge_graph(kg)
                if kg is None and architecture is not None:
                    kg = KnowledgeGraphBuilder(self.settings).build(profile, architecture)
                    self.database.save_knowledge_graph(kg)
                self._log("[repository_intelligence] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.REPOSITORY_INTELLIGENCE)
                classification = classify_repository(profile)
                architecture = self.database.get_latest_architecture(job.owner, job.repo, profile.commit_sha)
                if not diagram_ready(architecture) and self.settings.gitdiagram_provider != "disabled":
                    # A missing saved diagram is a normal result; outages and storage failures
                    # are distinct typed errors and must not be mislabeled as "generate a diagram".
                    architecture = await self._architecture_service.fetch_and_store(job.owner, job.repo, force_refresh=True, commit_sha=profile.commit_sha)
                if not diagram_ready(architecture):
                    # Never generate a substitute from source evidence. Wait for GitDiagram.
                    job.status = JobStatus.PAUSED
                    job.error = GenerationError(
                        stage=StageName.REPOSITORY_INTELLIGENCE.value, error_type="DiagramRequired",
                        message="GitDiagram does not have a usable architecture diagram yet.",
                        hint="Open GitDiagram to generate it, then check again.",
                        retryable=True,
                    )
                    rec.status = StageStatus.PENDING
                    rec.completed_at = None
                    rec.error = None
                    self.database.save_job_stage(rec)
                    job.updated_at = _utc_now()
                    self.database.save_video_job(job)
                    return job
                kg = self.database.get_latest_knowledge_graph(job.owner, job.repo, profile.commit_sha)
                if kg is None or (kg.architecture_artifact_id != architecture.artifact_id):
                    builder = KnowledgeGraphBuilder(self.settings)
                    kg = builder.build(profile, architecture)
                    self.database.save_knowledge_graph(kg)
                semantic = {}
                if kg is not None and kg.coverage.semantic.get("commit_sha") == profile.commit_sha and not force:
                    semantic = kg.coverage.semantic
                elif kg is not None:
                    try:
                        semantic = await analyze_profile(
                            profile, kg, self.settings, self.database,
                            cancelled=lambda: self._is_cancelled(job_id),
                        )
                        self.database.save_knowledge_graph(kg)
                    except asyncio.CancelledError:
                        raise RuntimeError("Job cancelled.")
                    except Exception as exc:
                        self._log(f"[repository_intelligence] semantic analysis unavailable: {type(exc).__name__}")
                        rec.warnings.append("Semantic analysis unavailable; using existing repository evidence.")
                intel = {
                    "semantic": {k: v for k, v in semantic.items() if k != "flows"},
                    "category": classification.category.value,
                    "confidence": classification.confidence,
                    "architecture_available": bool(architecture and architecture.components),
                    "architecture_version_status": architecture.version_status.value if architecture else "unavailable",
                    "component_count": len(architecture.components) if architecture else 0,
                    "graph_nodes": len(kg.nodes) if kg else 0,
                    "graph_edges": len(kg.edges) if kg else 0,
                }
                if semantic:
                    _write_json(job_dir / "architecture" / "semantic_flows.json", {
                        "commit_sha": profile.commit_sha, "flows": semantic.get("flows", []),
                    })
                if kg is not None:
                    _write_json(job_dir / "architecture" / "knowledge_graph.json", kg.model_dump(mode="json"))
                _write_json(p_intel, intel)
                if architecture is not None:
                    _write_json(job_dir / "architecture" / "architecture.json", architecture.model_dump(mode="json"))
                mark_done(rec, t0, outputs=["architecture/intelligence.json"], metrics=intel)

            if not diagram_ready(architecture):
                job.status = JobStatus.FAILED
                job.error = GenerationError(
                    stage=StageName.REPOSITORY_INTELLIGENCE.value,
                    error_type="LegacyJob",
                    message="This checkpoint does not contain a GitDiagram architecture.",
                    hint="Start a new video and prepare its GitDiagram first.",
                    retryable=False,
                )
                job.updated_at = _utc_now()
                self.database.save_video_job(job)
                return job

            # The web flow previews a pinned diagram before any text model
            # requests. Existing CLI/direct jobs keep their original behavior.
            if job.request.review_diagram and not job.diagram_preview_approved:
                preview_path = job_dir / "architecture" / "preview.svg"
                driver = Path(__file__).resolve().parents[2] / "renderer" / "src" / "cli" / "diagram-preview.mjs"
                result = await asyncio.to_thread(
                    subprocess.run,
                    ["node", str(driver), str(job_dir / "architecture" / "architecture.json"), str(preview_path)],
                    capture_output=True, text=True, check=False, timeout=30,
                )
                if result.returncode or not preview_path.is_file():
                    raise RuntimeError("Could not render the architecture preview.")
                job.status = JobStatus.PAUSED
                job.error = GenerationError(
                    stage=StageName.REPOSITORY_INTELLIGENCE.value, error_type="DiagramReady",
                    message="GitDiagram preview is ready.",
                    hint="Review the diagram, then choose Generate Video.",
                    retryable=True,
                )
                job.updated_at = _utc_now()
                self.database.save_video_job(job)
                return job

            # --------------------------------------------------------------
            # STAGE 3: Targeted Pinned Source Evidence Retrieval
            # --------------------------------------------------------------
            p_ev = job_dir / "evidence" / "evidence.json"
            if should_skip(StageName.EVIDENCE_RETRIEVAL, p_ev):
                ev_data = json.loads(p_ev.read_text(encoding="utf-8"))
                excerpts = ev_data["excerpts"]
                evidence_map = ev_data["evidence_map"]
                self._log("[evidence_retrieval] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.EVIDENCE_RETRIEVAL)
                evidence_map = {
                    "ev:doc:readme": {"source": "README.md", "summary": (profile.readme or profile.description or "")[:1800]},
                    "ev:declared:pyproject": {
                        "source": "declared_dependencies",
                        "summary": ", ".join(f"{t.name} ({t.context.value})" for t in profile.technologies[:8]),
                    },
                }
                if architecture and architecture.components:
                    evidence_map["ev:arch:gitdiagram"] = {
                        "source": f"{architecture.provider_name} (version_status={architecture.version_status.value})",
                        "summary": "Inferred architecture groups: "
                                   + str(sorted({c.group for c in architecture.components if c.group})[:6]),
                    }

                # Index-ranked, commit-pinned retrieval for any supported repository.
                # Tests inject known fixture data explicitly; no repository special-casing.
                if self._source_fixture:
                    excerpts = self._source_fixture(profile)
                    if any(ex.get("commit_sha") != profile.commit_sha for ex in excerpts):
                        raise ValueError("Source fixture commit does not match repository.")
                    for ex in excerpts:
                        evidence_map[ex["evidence_id"]] = {
                            "source": f"{ex['file_path']}:{ex['start_line']}-{ex['end_line']}",
                            "symbol": ex.get("symbol", ""), "snippet": ex["content"][:460],
                        }
                else:
                    indexed={f.path:f for f in profile.files if f.included and f.entry_type=="blob"}
                    ranked=semantic_context(kg, limit=10).get("symbols",[])
                    preferred={}
                    for sym in ranked:
                        if sym.get("path") in indexed:
                            preferred.setdefault(sym["path"],[]).append(sym["name"].split(".")[-1])
                    selected=list(preferred)
                    selected += [f.path for f in indexed.values() if f.is_entrypoint]
                    selected += sorted(indexed,key=lambda p:(any(x in p.lower().split("/") for x in ("tests","test","examples","docs")),p))
                    candidates=list(dict.fromkeys(path for path in selected
                          if path in indexed and language_for(path) in {"python","javascript","typescript","tsx"}))
                    cap=min(self.settings.max_source_files_per_generation,3)
                    remaining=min(self.settings.max_total_download_bytes,750000)
                    cache_dir=Path("data/source_cache") / f"{job.owner.lower()}_{job.repo.lower()}_{profile.commit_sha}"
                    if candidates:
                        async with GitHubClient(self.settings) as client:
                            for fpath in candidates[:cap]:
                                if self._is_cancelled(job_id):
                                    raise RuntimeError("Job cancelled during source retrieval.")
                                if remaining<=0:
                                    break
                                max_size=min(self.settings.max_file_size_bytes,remaining)
                                # Hash key avoids path collisions, escaping and Windows filename issues.
                                cf=cache_dir/(hashlib.sha256(fpath.encode()).hexdigest()+".src")
                                try:
                                    raw_bytes=cf.read_bytes() if cf.is_file() and cf.stat().st_size<=max_size else await client.get_file_content(
                                        profile.identity,fpath,profile.commit_sha,max_size_bytes=max_size)
                                except (OSError,GitHubClientError):
                                    continue
                                if not raw_bytes or len(raw_bytes)>max_size or is_binary_or_generated(fpath,raw_bytes):
                                    continue
                                remaining-=len(raw_bytes)
                                try:
                                    txt=raw_bytes.decode("utf-8")
                                    cache_dir.mkdir(parents=True,exist_ok=True)
                                    if not cf.is_file():cf.write_bytes(raw_bytes)
                                except (UnicodeDecodeError,OSError):
                                    continue
                                lang=language_for(fpath) or "text"
                                ex=build_source_excerpt(repository_id=profile.identity.full_name,commit_sha=profile.commit_sha,
                                    file_path=fpath,full_source=txt,preferred_symbols=preferred.get(fpath),max_lines=22,language=lang)
                                excerpts.append(ex.to_dict())
                                evidence_map[ex.evidence_id]={"source":f"{ex.file_path}:{ex.start_line}-{ex.end_line}",
                                    "symbol":", ".join(ex.symbols),"snippet":ex.content[:520]}
                # Semantic IDs refer to commit-pinned syntax, not executed runtime traces.
                for sym in semantic_context(kg).get("symbols", []):
                    evidence_map[sym["evidence_id"]] = {
                        "source": f"{sym['path']}:{sym['line']}-{sym.get('end_line') or sym['line']}",
                        "symbol": sym["name"], "summary": "Static syntax: " + sym["kind"],
                        "commit_sha": profile.commit_sha,
                    }
                _write_json(p_ev, {"commit_sha": profile.commit_sha, "excerpts": excerpts, "evidence_map": evidence_map})
                mark_done(rec, t0, outputs=["evidence/evidence.json"], metrics={"excerpts_verified": len(excerpts), "evidence_items": len(evidence_map)})

            # --------------------------------------------------------------
            # STAGE 4: Educational Planning (global narrative thread + chapters)
            # --------------------------------------------------------------
            p_plan = job_dir / "storyboard" / "plan.json"
            router = router_ref
            if should_skip(StageName.EDUCATIONAL_PLANNING, p_plan):
                global_plan = _GlobalNarrativePlan.model_validate_json(p_plan.read_text(encoding="utf-8"))
                self._log("[educational_planning] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.EDUCATIONAL_PLANNING)
                has_arch = bool(architecture and architecture.components)
                objs = plan_educational_objectives(
                    repo_name=f"{job.owner}/{job.repo}",
                    category=classification.category.value,
                    has_architecture=has_arch,
                    has_source_excerpts=bool(excerpts),
                    has_usable_screenshots=False,
                )
                adaptive = select_adaptive_chapters(
                    category=classification.category.value,
                    has_architecture=has_arch,
                    has_source_excerpts=bool(excerpts),
                    has_usable_screenshots=False,
                )
                group_walkthroughs = build_group_walkthroughs(architecture, max_groups=5)
                separate_sections = {"diagram_overview", "diagram_focus"} if has_arch else set()
                if profile.technologies:
                    separate_sections.add("tech_stack")
                plan_sys_prompt = OVERVIEW_PLAN_PROMPT
                plan_payload = {
                    "repository": f"{job.owner}/{job.repo}",
                    "video_type": job.video_type,
                    "category": classification.category.value,
                    "objectives": [{"id": o.objective_id, "statement": o.statement} for o in objs],
                    "recommended_templates": [chapter for chapter in adaptive if chapter["template"] not in separate_sections],
                    "separately_assembled_sections": sorted(separate_sections),
                    "available_evidence_ids": sorted(evidence_map.keys()),
                    "evidence_summaries": {eid: {"source":str(evidence_map[eid].get("source",""))[:120],
                        "summary":str(evidence_map[eid].get("summary") or evidence_map[eid].get("snippet") or "")[:240]}
                        for eid in sorted(evidence_map)[:14]},
                    "semantic_context": {k:v for k,v in semantic_context(kg,limit=5,allowed_ids=set(evidence_map)).items() if k!="flows"},
                    "architecture_version_status": architecture.version_status.value if architecture else "unavailable",
                    "architecture_groups": [
                        {
                            "group_name": g.group_name,
                            "component_ids": g.component_ids,
                            "component_names": [c.name for c in g.components],
                        }
                        for g in group_walkthroughs
                    ],
                }
                routed_plan = await router.route_structured(
                    task_type="chapter_planning",
                    chapter_id=None,
                    system_prompt=plan_sys_prompt,
                    user_payload=plan_payload,
                    response_model=_GlobalNarrativePlan,
                    usage_tracker=tracker,
                    repository_id=f"{job.owner}/{job.repo}",
                    commit_sha=profile.commit_sha,
                    prompt_version="4.1.0",
                )
                global_plan = routed_plan.result.data
                provider_used = routed_plan.result.provider_name
                model_used = routed_plan.result.model_name
                is_mock = getattr(routed_plan.result, "is_mock", False)
                _write_json(p_plan, global_plan.model_dump(mode="json"))
                mark_done(rec, t0, outputs=["storyboard/plan.json"], metrics={"chapters_planned": len(global_plan.chapters), "provider": provider_used, "model": model_used})

            # --------------------------------------------------------------
            # STAGE 5: Chapter-Level Narration & Visual Direction
            # --------------------------------------------------------------
            p_sb = job_dir / "storyboard" / "storyboard.json"
            localization_pending=job_dir/"storyboard"/"localization_pending.json"
            if should_skip(StageName.CHAPTER_GENERATION,p_sb) or (not force and p_sb.is_file() and localization_pending.is_file()):
                storyboard = VideoStoryboard.model_validate_json(p_sb.read_text(encoding="utf-8"))
                is_mock = storyboard.is_mock
                provider_used, model_used = storyboard.provider_name, storyboard.model_name
                self._log("[chapter_generation] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.CHAPTER_GENERATION)
                valid_tpl = {t.value for t in SceneTemplate}
                chapters_out: list[VideoChapter] = []
                prev_summaries: list[str] = []
                known_eids = set(evidence_map.keys())
                ch_cache_dir = job_dir / "storyboard" / "chapters"
                ch_cache_dir.mkdir(parents=True, exist_ok=True)

                for ch in global_plan.chapters:
                    if self._is_cancelled(job_id):
                        raise RuntimeError("Job cancelled during chapter generation.")
                    # The architecture tour and deterministic technology curriculum
                    # replaces these planned chapters. Avoid buying or burning
                    # free requests for scripts/visuals which are discarded.
                    if not is_mock:
                        if ch.template in {"diagram_overview","diagram_focus"} and architecture and architecture.components and architecture.mermaid_source:
                            continue
                        if ch.template=="tech_stack" and profile.technologies:
                            continue
                    ch_file = ch_cache_dir / f"{ch.chapter_id}.json"
                    if ch_file.exists() and not force:
                        vc = VideoChapter.model_validate_json(ch_file.read_text(encoding="utf-8"))
                        chapters_out.append(vc)
                        prev_summaries.append(f"{vc.title}: {vc.learning_objective}")
                        continue

                    tpl_val = ch.template if ch.template in valid_tpl else "mascot_intro"
                    local_eids = [e for e in ch.evidence_ids if e in known_eids] or sorted(known_eids)[:2]
                    has_readme = bool((profile.readme or "").strip())
                    if tpl_val == "mascot_intro" and has_readme and "ev:doc:readme" in known_eids and "ev:doc:readme" not in local_eids:
                        local_eids = ["ev:doc:readme", *local_eids]
                    ch_ev = {eid: evidence_map[eid] for eid in local_eids if eid in evidence_map}

                    arch_rule = (
                        "Never call inferred GitDiagram connections 'verified' when version status is 'unknown'. "
                        if (architecture and architecture.version_status.value == "unknown")
                        else ""
                    )
                    readme_intro_rule = (
                        "Analyze and ground this Intro & Purpose chapter primarily in README.md (`ev:doc:readme`): "
                        "state clearly what the project does, the problem it solves, and who uses it based on the README. "
                        if (tpl_val == "mascot_intro" and has_readme)
                        else ""
                    )
                    length_rule = (
                        "Keep this Intro & Purpose chapter SHORT and punchy (2 short paragraphs, ~55-75 words total). "
                        + readme_intro_rule
                        if tpl_val == "mascot_intro"
                        else "Write short clear paragraphs (~55-95 words), leaving room for the required group tour and technology explanation. "
                    )
                    routed_ch = await router.route_structured(
                        task_type="scriptwriting",
                        chapter_id=ch.chapter_id,
                        system_prompt=chapter_narration_prompt(f'{job.owner}/{job.repo}', length_rule, arch_rule),
                        user_payload={
                            "repository": f"{job.owner}/{job.repo}",
                            "narrative_thread": global_plan.narrative_thread,
                            "opening_question": global_plan.opening_question,
                            "previous_chapters": prev_summaries,
                            "chapter": ch.model_dump(),
                            "evidence": ch_ev,
                             "semantic_context": {k:v for k,v in semantic_context(kg,ch.title,limit=6,allowed_ids=set(ch_ev)).items() if k!="flows" or tpl_val=="user_flow"},
                        },
                        response_model=_ChapterNarrationDraft,
                        usage_tracker=tracker,
                        repository_id=f"{job.owner}/{job.repo}",
                        commit_sha=profile.commit_sha,
                        prompt_version="4.1.0",
                    )
                    provider_used = routed_ch.result.provider_name
                    model_used = routed_ch.result.model_name
                    draft = routed_ch.result.data
                    clean_eids = [e for e in draft.evidence_ids if e in known_eids] or local_eids
                    segs = [
                        NarrationSegment(
                            segment_id=f"{ch.chapter_id}_n{i+1}",
                            text=strip_inline_evidence_markers(p.strip()),
                            evidence_ids=clean_eids,
                        )
                        for i, p in enumerate(draft.narration_paragraphs)
                        if strip_inline_evidence_markers(p.strip())
                    ]

                    # Real per-chapter visual direction (routes to Groq via visual_direction task)
                    snippet_info = None
                    if tpl_val == "code_walkthrough" and excerpts:
                        ex0 = excerpts[0]
                        lines_with_nums = "\n".join(
                            f"{ex0['start_line'] + li}: {ln}"
                            for li, ln in enumerate(str(ex0["content"]).splitlines()[:20])
                        )
                        snippet_info = {"file_path": ex0["file_path"], "start_line": ex0["start_line"], "end_line": ex0["end_line"], "numbered_code": lines_with_nums}

                    routed_vis = await router.route_structured(
                        task_type="visual_direction",
                        chapter_id=ch.chapter_id,
                        system_prompt=chapter_visual_prompt(f'{job.owner}/{job.repo}'),
                        user_payload={
                            "repository": f"{job.owner}/{job.repo}",
                            "template": tpl_val,
                            "chapter_title": ch.title,
                            "learning_objective": ch.learning_objective,
                            "narration_text": " ".join(s.text for s in segs),
                            "code_excerpt": snippet_info,
                             "semantic_context": {k:v for k,v in semantic_context(kg,ch.title,limit=4,allowed_ids=set(ch_ev)).items() if k!="flows" or tpl_val=="user_flow"},
                        },
                        response_model=_ChapterVisualPlan,
                        usage_tracker=tracker,
                        repository_id=f"{job.owner}/{job.repo}",
                        commit_sha=profile.commit_sha,
                        prompt_version="3.7.0",
                    )
                    vis_plan = routed_vis.result.data
                    shots = build_graph_shot(
                        ch.chapter_id, ch.title, " ".join(s.text for s in segs),
                        graph_nodes=vis_plan.graph_nodes, graph_edges=vis_plan.graph_edges,
                        graph_events=vis_plan.graph_events,
                        flow_steps=[fs.model_dump() for fs in vis_plan.flow_steps],
                        semantic=semantic_context(kg, ch.title, limit=4, allowed_ids=set(ch_ev)),
                    ) if tpl_val == "user_flow" else []
                    visual_beats = [
                        VisualBeat(
                            beat_id=f"{ch.chapter_id}_b{bi+1}",
                            trigger_phrase=b.trigger_phrase,
                            start_offset_ratio=b.start_offset_ratio,
                            action=b.action,
                            title=b.title,
                            detail=b.detail,
                            equation=b.equation,
                            doodle=b.doodle,
                            highlight_lines=b.highlight_lines,
                            target_step_index=b.target_step_index,
                            character_gesture=b.character_gesture,
                        )
                        for bi, b in enumerate(vis_plan.visual_beats[:5])
                    ]
                    cues = [AnimationCue(cue_id=f"{ch.chapter_id}_enter", action=AnimationAction.ENTER, target_id="mascot", scene_event="scene_start")]
                    if draft.trigger_phrase and any(draft.trigger_phrase.lower() in s.text.lower() for s in segs):
                        cues.append(AnimationCue(cue_id=f"{ch.chapter_id}_hi", action=AnimationAction.HIGHLIGHT, target_id=tpl_val, trigger_phrase=draft.trigger_phrase))

                    vc = VideoChapter(
                        chapter_id=ch.chapter_id,
                        order=ch.order,
                        title=ch.title,
                        learning_objective=ch.learning_objective,
                        explanation_scope=ch.learning_objective,
                        component_ids=ch.component_ids,
                        required_evidence_ids=clean_eids,
                        suggested_templates=[tpl_val],
                        scenes=[VideoScene(
                            scene_id=f"{ch.chapter_id}_s1",
                            chapter_id=ch.chapter_id,
                            template=SceneTemplate(tpl_val),
                            title=ch.title,
                            narration=segs,
                            visual_beats=visual_beats,
                            shots=shots,
                            problem_title=vis_plan.problem_title,
                            problem_text=vis_plan.problem_text,
                            problem_items=vis_plan.problem_items,
                            solution_title=vis_plan.solution_title,
                            solution_text=vis_plan.solution_text,
                            solution_items=vis_plan.solution_items,
                            flow_steps=[fs.model_dump() for fs in vis_plan.flow_steps],
                            code_highlight_lines=vis_plan.code_highlight_lines,
                            component_ids=ch.component_ids,
                            character=CharacterInstruction(
                                position="left",
                                action=AnimationAction.EXPLAIN,
                                expression=vis_plan.character_expression,
                                target_element_id=vis_plan.character_gesture,
                            ),
                            animation_cues=cues,
                        )],
                    )
                    _write_json(ch_file, vc.model_dump(mode="json"))
                    chapters_out.append(vc)
                    prev_summaries.append(f"{vc.title}: {vc.learning_objective}")

                if not is_mock:
                    roles = await draft_component_explanations(
                        router, architecture, evidence_map, kg, usage_tracker=tracker,
                        repository_id=f"{job.owner}/{job.repo}", commit_sha=profile.commit_sha,
                        cancelled=lambda: self._is_cancelled(job_id),
                    )
                    tech_roles = await draft_technology_explanations(
                        router, profile, architecture, evidence_map, usage_tracker=tracker,
                        repository_id=f"{job.owner}/{job.repo}", commit_sha=profile.commit_sha,
                    )
                    _write_json(p_ev, {"commit_sha": profile.commit_sha, "excerpts": excerpts, "evidence_map": evidence_map})
                    chapters_out = ensure_architecture_tour(chapters_out, architecture, evidence_map, role_overrides=roles)
                    chapters_out = enforce_overview_progression(chapters_out, profile, evidence_map, technology_overrides=tech_roles)
                storyboard = VideoStoryboard(
                    storyboard_id=f"sb:{job_id}",
                    identity=profile.identity,
                    commit_sha=profile.commit_sha,
                    mode="OVERVIEW",
                    repository_category=classification.category.value,
                    title=global_plan.title,
                    summary=global_plan.summary,
                    provider_name="router",
                    model_name=model_used or "multi-provider",
                    is_mock=is_mock,
                    prompt_version="3.1.0",
                    architecture_artifact_id=architecture.artifact_id if architecture else None,
                    architecture_version_status=architecture.version_status.value if architecture else "unavailable",
                    chapters=chapters_out,
                )
                _write_json(p_sb, storyboard.model_dump(mode="json"))
                self._write_narration_md(storyboard, global_plan, job_dir / "storyboard" / "narration.md")
                usage_payload = {
                    "provider_used": provider_used,
                    "model_used": model_used,
                    "summary": tracker.summarize().model_dump(mode="json"),
                    "records": [r.model_dump(mode="json") for r in tracker.records],
                }
                _write_json(job_dir / "storyboard" / "provider_usage.json", usage_payload)
                total_w = sum(len(s.text.split()) for c in storyboard.chapters for sc in c.scenes for s in sc.narration)
                mark_done(rec, t0, outputs=["storyboard/storyboard.json", "storyboard/narration.md", "storyboard/provider_usage.json"], metrics={"chapters": len(chapters_out), "narration_words": total_w})

            if storyboard.narration_language != job.narration_language or (job.narration_language=='hinglish' and any(not seg.spoken_text for ch in storyboard.chapters for sc in ch.scenes for seg in sc.narration)):
                t0=time.monotonic()
                _write_json(localization_pending,{"target":job.narration_language,"source":storyboard.narration_language})
                rec=mark_running(StageName.CHAPTER_GENERATION)
                if job.narration_language == "hinglish":
                    tracker.enable_localization_budget(
                        additional_requests=cfg_budgets.max_localization_llm_calls if cfg_budgets else 0,
                        additional_tokens=cfg_budgets.max_localization_tokens if cfg_budgets else 20_000,
                    )
                def checkpoint_translation(partial):
                    tmp = p_sb.with_suffix(".localizing.tmp")
                    tmp.write_text(partial.model_dump_json(indent=2),encoding="utf-8")
                    tmp.replace(p_sb)
                storyboard=await localize_storyboard(storyboard,job.narration_language,router,tracker,
                     repo_id=f"{job.owner}/{job.repo}",commit_sha=profile.commit_sha,
                     on_batch=checkpoint_translation)
                p_sb.write_text(storyboard.model_dump_json(indent=2),encoding="utf-8")
                self._write_narration_md(storyboard,global_plan,job_dir/"storyboard"/"narration.md")
                _write_json(job_dir/"storyboard"/"provider_usage.json",{"provider_used":provider_used,"model_used":model_used,
                    "narration_language":job.narration_language,"summary":tracker.summarize().model_dump(mode="json"),
                    "records":[r.model_dump(mode="json") for r in tracker.records]})
                mark_done(rec,t0,outputs=["storyboard/storyboard.json","storyboard/narration.md","storyboard/provider_usage.json"],
                          metrics={"narration_language":job.narration_language})
                localization_pending.unlink(missing_ok=True)
            # --------------------------------------------------------------
            # STAGE 6: Quality Evaluation & Gating
            # --------------------------------------------------------------
            p_q = job_dir / "storyboard" / "quality_report.json"
            if should_skip(StageName.QUALITY_EVALUATION, p_q):
                quality_after = json.loads(p_q.read_text(encoding="utf-8"))
                self._log("[quality_evaluation] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.QUALITY_EVALUATION)
                known_eids = set(evidence_map.keys())
                q = evaluate_storyboard_quality(
                    storyboard,
                    known_evidence_ids=known_eids,
                    has_source_excerpts=bool(excerpts),
                    min_words_per_chapter_warning=45,
                    require_execution_flow=True,
                )
                quality_before = q.to_dict()
                quality_after = q.to_dict()
                _write_json(p_q, {"before_revision": quality_before, "after_revision": quality_after})
                if not q.structurally_valid:
                    raise RuntimeError(f"Critical quality failures blocked rendering: {[i.message for i in q.issues if i.severity == 'critical']}")
                q_warns = [i.message for i in q.issues if i.severity == "warning"]
                mark_done(
                    rec, t0,
                    status=StageStatus.COMPLETED_WITH_WARNINGS if q_warns else StageStatus.COMPLETED,
                    outputs=["storyboard/quality_report.json"],
                    warnings=q_warns,
                    metrics={"words": q.narration_word_count, "evidence_coverage": q.evidence_coverage_ratio, "critical": q.critical_count, "warnings": q.warning_count},
                )

            # --------------------------------------------------------------
            # STAGE 7: Audio Synthesis (Edge TTS per scene, cached)
            # --------------------------------------------------------------
            p_audio_meta = job_dir / "audio" / "audio_records.json"
            if should_skip(StageName.AUDIO_SYNTHESIS, p_audio_meta):
                scene_audio_records = json.loads(p_audio_meta.read_text(encoding="utf-8"))
                self._log("[audio_synthesis] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.AUDIO_SYNTHESIS)
                scene_audio_records, total_audio_dur = await synthesize_audio(
                    job=job, job_dir=job_dir, storyboard=storyboard, settings=self.settings,
                    audio_provider=self._audio_provider, force=force, warnings=rec.warnings,
                    is_cancelled=lambda: self._is_cancelled(job_id), log=self._log,
                    write_json=_write_json,
                )
                mark_done(rec, t0, outputs=["audio/audio_records.json", "composition/narration.mp3"], metrics={"scenes": len(scene_audio_records), "total_audio_seconds": round(total_audio_dur, 2)})

            # --------------------------------------------------------------
            # STAGE 8: Timeline Compilation
            # --------------------------------------------------------------
            p_tl = job_dir / "timeline" / "timeline.json"
            if should_skip(StageName.TIMELINE_COMPILATION, p_tl):
                timeline_payload = json.loads(p_tl.read_text(encoding="utf-8"))
                self._log("[timeline_compilation] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.TIMELINE_COMPILATION)
                cursor = 0.0
                scenes_tl = []
                global_subs = []
                from backend.models.audio import SubtitleSegment

                sb_scenes = {
                    sc.scene_id: sc
                    for ch in (storyboard.chapters if storyboard else [])
                    for sc in ch.scenes
                }
                for sr in scene_audio_records:
                    dur = float(sr["scene_duration_seconds"])
                    sc_model = sb_scenes.get(sr["scene_id"])
                    resolved_beats: list[dict[str, Any]] = []
                    if sc_model and sc_model.visual_beats:
                        total_b = len(sc_model.visual_beats)
                        for bi, b in enumerate(sc_model.visual_beats):
                            bd = b.model_dump(mode="json")
                            if job.narration_language=="hinglish":bd["trigger_phrase"]=b.spoken_trigger_phrase or (b.trigger_phrase if b.trigger_phrase and b.trigger_phrase.casefold() in sr.get("spoken_narration","").casefold() else None)
                            bd["resolved_time_seconds"] = _resolve_beat_time(bd, sr.get("spoken_subtitles",sr["subtitles"]), dur, bi, total_b,sr.get("word_timings"))
                            resolved_beats.append(bd)

                    char_gesture = (
                        sc_model.character.target_element_id
                        if (sc_model and sc_model.character.target_element_id)
                        else None
                    )
                    scene_obj: dict[str, Any] = {
                        "scene_id": sr["scene_id"],
                        "template": sr["template"],
                        "title": sr["title"],
                        "subtitle": f"{job.owner}/{job.repo} · {job.commit_sha[:12] if job.commit_sha else ''}",
                        "summary": truncate_summary_safely(sr["original_narration"], 220),
                        "original_narration": sr["original_narration"],
                        "spoken_narration": sr.get("spoken_narration",sr["original_narration"]),
                        "spoken_subtitles": sr.get("spoken_subtitles",sr["subtitles"]),
                        "video_start_seconds": round(cursor, 3),
                        "duration_seconds": round(dur, 3),
                        "subtitles": sr["subtitles"],
                        "word_timings": sr.get("word_timings",[]),
                        "mouth_events": sr.get("mouth_events",[]),
                        "visual_beats": resolved_beats,
                        "character": {
                            "gesture": char_gesture,
                            "expression": sc_model.character.expression if sc_model else None,
                            "position": sc_model.character.position.value if sc_model else "left",
                        },
                    }
                    # Attach template-specific grounded data (ZERO generic HTTP fallbacks or placeholders!)
                    if sr["template"] == "tech_stack":
                        tech_beats = {b.target_id: b for b in sc_model.visual_beats if b.target_id} if sc_model else {}
                        ordered = list(tech_beats) or [t.name for t in profile.technologies[:6]]
                        by_name = {t.name: t for t in profile.technologies}
                        scene_obj["technologies"] = []
                        for name in ordered:
                            t = by_name.get(name)
                            if not t:
                                continue
                            b = tech_beats.get(name)
                            scene_obj["technologies"].append({
                                "name":name,"context":b.properties.get("technology_context",t.context.value) if b else t.context.value,
                                "version":t.version or "", "role":b.detail if b and b.detail else f"Detected in {t.source_file}"
                            })
                    elif sr["template"] == "problem_solution" and sc_model:
                        scene_obj["problem_title"] = sc_model.problem_title
                        scene_obj["problem_text"] = sc_model.problem_text
                        scene_obj["problem_items"] = sc_model.problem_items
                        scene_obj["solution_title"] = sc_model.solution_title
                        scene_obj["solution_text"] = sc_model.solution_text
                        scene_obj["solution_items"] = sc_model.solution_items
                    elif sr["template"] in {"diagram_overview", "diagram_focus"}:
                        scene_obj["show_mascot"] = False
                        if sr["template"] == "diagram_focus" and architecture and architecture.components:
                            if sc_model and sc_model.component_ids:
                                fids = list(sc_model.component_ids)
                                scene_obj["focus_component_ids"] = fids
                                # Attach structured component flow cards (filename + full path + what it does + called from + sends to)
                                all_groups = build_group_walkthroughs(architecture, max_groups=None)
                                fid_set = set(fids)
                                g_comps = []
                                for gw in all_groups:
                                    for cinfo in gw.components:
                                        if cinfo.component_id in fid_set:
                                            info = cinfo.to_dict()
                                            matched = next((b for b in sc_model.visual_beats if b.target_id == cinfo.component_id and b.detail), None)
                                            if matched:
                                                info["description"] = matched.detail
                                            g_comps.append(info)
                                if g_comps:
                                    scene_obj["group_components"] = g_comps
                            else:
                                target_cid = architecture.components[0].id
                                scene_obj["focus_component_ids"] = [target_cid]
                    elif sr["template"] == "code_walkthrough" and excerpts:
                        cited=[eid for seg in sc_model.narration for eid in seg.evidence_ids] if sc_model else []
                        by_id={ex["evidence_id"]:ex for ex in excerpts}
                        ex0 = next((by_id[eid] for eid in cited if eid in by_id),excerpts[0])
                        scene_obj["show_mascot"] = False
                        hi_lines = (
                            sc_model.code_highlight_lines
                            if (sc_model and sc_model.code_highlight_lines)
                            else [ex0["start_line"], ex0["start_line"] + 1]
                        )
                        scene_obj["code_snippet"] = {
                            "path": ex0["file_path"],
                            "commit_sha": ex0["commit_sha"],
                            "language": ex0.get("language") or language_for(ex0["file_path"]) or "text",
                            "start_line": ex0["start_line"],
                            "code": ex0["content"],
                            "highlight_lines": hi_lines,
                        }
                    elif sr["template"] == "user_flow" and sc_model and sc_model.flow_steps:
                        scene_obj["flow_steps"] = sc_model.flow_steps
                    if sc_model and sc_model.shots:
                        shots=[x.model_copy(deep=True) for x in sc_model.shots]
                        if job.narration_language=="hinglish":
                            for shot in shots:
                                shot.trigger_phrase=shot.spoken_trigger_phrase
                                for event in shot.animations:event.trigger_phrase=event.spoken_trigger_phrase
                        scene_obj["shots"] = time_shots(shots, round(dur,3), subtitles=sr.get("spoken_subtitles",sr["subtitles"]))
                    removed=strip_legacy_director_text(scene_obj)
                    if removed:
                        rec.warnings.append(f"Removed {removed} internal visual direction beat(s) from {sr['scene_id']}.")
                    scenes_tl.append(scene_obj)
                    for sub in sr["subtitles"]:
                        global_subs.append(SubtitleSegment(
                            index=len(global_subs) + 1,
                            start_seconds=round(cursor + sub["start_seconds"], 4),
                            end_seconds=round(cursor + sub["end_seconds"], 4),
                            text=sub["text"],
                        ))
                    cursor += dur

                (job_dir / "video" / "final.srt").write_text(format_srt(global_subs), encoding="utf-8")
                (job_dir / "video" / "final.vtt").write_text(format_vtt(global_subs), encoding="utf-8")
                timeline_payload = {
                    "composition_id": job_id,
                    "title": storyboard.title,
                    "brand_label": f"RepoSketch · {job.repo}",
                    "character_style": job.character_style,
                    "narration_language":job.narration_language,
                    "total_duration_seconds": round(cursor, 3),
                    "audio_src": "narration.mp3",
                    "audio_start_seconds": 0.0,
                    "audio_duration_seconds": round(cursor, 3),
                    "architecture_artifact": architecture.model_dump(mode="json") if architecture else None,
                    "scenes": scenes_tl,
                }
                _write_json(p_tl, timeline_payload)
                mark_done(rec, t0, outputs=["timeline/timeline.json", "video/final.srt", "video/final.vtt"], metrics={"total_duration_seconds": round(cursor, 2), "subtitles": len(global_subs)})

            # --------------------------------------------------------------
            # STAGE 9: Dynamic Composition Generation (CompositionBuilder.js)
            # --------------------------------------------------------------
            comp_dir = job_dir / "composition"
            if should_skip(StageName.COMPOSITION_GENERATION, comp_dir / "index.html"):
                self._log("[composition_generation] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.COMPOSITION_GENERATION)
                vis_report = validate_timeline_visuals(timeline_payload)
                _write_json(job_dir / "timeline" / "visual_validation.json", vis_report.to_dict())
                if not vis_report.passed:
                    crit = [i.message for i in vis_report.issues if i.severity == "critical"]
                    raise RuntimeError(f"Critical visual validation failures blocked rendering: {crit}")
                v_warns = [i.message for i in vis_report.issues if i.severity == "warning"]
                rec.warnings.extend(v_warns)
                c_manifest = await asyncio.to_thread(
                    build_composition_with_node, payload_path=p_tl,
                    comp_dir=comp_dir,
                    manifest_out_path=comp_dir / "composition_manifest.json",
                )
                mark_done(
                    rec,
                    t0,
                    status=StageStatus.COMPLETED_WITH_WARNINGS if v_warns else StageStatus.COMPLETED,
                    outputs=["composition/index.html", "composition/composition_manifest.json", "timeline/visual_validation.json"],
                    warnings=v_warns,
                    metrics={
                        "scenes": c_manifest.get("scene_count", 0),
                        "visual_beats": vis_report.total_visual_beats,
                        "distinct_gestures": len(vis_report.distinct_gestures),
                    },
                )

            # --------------------------------------------------------------
            # STAGE 10: HyperFrames Rendering
            # --------------------------------------------------------------
            if self._skip_render:
                rec = mark_running(StageName.HYPERFRAMES_RENDERING)
                mark_done(rec, time.monotonic(), status=StageStatus.SKIPPED, metrics={"skipped_reason": "skip_render=True"})
            elif should_skip(StageName.HYPERFRAMES_RENDERING, final_mp4):
                self._log("[hyperframes_rendering] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.HYPERFRAMES_RENDERING)
                render_seconds = await render_video(
                    comp_dir, final_mp4, is_cancelled=lambda: self._is_cancelled(job_id),
                )
                mark_done(rec, t0, outputs=["video/final.mp4"], metrics={"render_seconds": render_seconds, "size_bytes": final_mp4.stat().st_size if final_mp4.exists() else 0})

            # --------------------------------------------------------------
            # STAGE 11: Final Verification & Manifest
            # --------------------------------------------------------------
            t0 = time.monotonic()
            rec = mark_running(StageName.FINAL_VERIFICATION)
            v_dur, v_size, v_res, v_fps, a_sr = 0.0, 0, "1920x1080", "30/1", "48000"
            if final_mp4.exists():
                probe = probe_media_streams(final_mp4)
                v_size = final_mp4.stat().st_size
                v_dur = float(probe.get("format", {}).get("duration", 0.0))
                for st in probe.get("streams", []):
                    if st.get("codec_type") == "video":
                        v_res = f"{st.get('width')}x{st.get('height')}"
                        v_fps = str(st.get("r_frame_rate", "30/1"))
                    elif st.get("codec_type") == "audio":
                        a_sr = str(st.get("sample_rate", "48000"))

            if not self._skip_render:
                expected_duration=float(timeline_payload.get("total_duration_seconds",0))
                if not final_mp4.is_file() or v_size <= 0 or v_res != "1920x1080" or not math.isfinite(v_dur) or v_dur <= 0:
                    raise RuntimeError("Final video failed media verification.")
                if abs(v_dur-expected_duration)>max(0.4,expected_duration*0.01):
                    raise RuntimeError("Final video duration does not match the compiled timeline.")
                if not any(x.get("codec_type")=="audio" for x in probe.get("streams",[])):
                    raise RuntimeError("Final video is missing its narration audio stream.")

            if not self._skip_render:
                frame_quality=await asyncio.to_thread(inspect_rendered_frames, final_mp4,timeline_payload,job_dir/"previews")
                _write_json(job_dir/"previews"/"frame_quality.json",frame_quality)
                if frame_quality["sampled"] and frame_quality["blank"]==frame_quality["sampled"]:
                    raise RuntimeError("Every sampled video frame is blank.")
                if frame_quality["blank"] or frame_quality["unavailable"]:
                    warning = "Frame QA found blank or unavailable midpoint samples; manual review recommended."
                    job.warnings.append(warning)
                    logger.warning("[%s/%s] %s", job.job_id, rec.stage.value, warning)

            artifacts = [
                VideoArtifact(name=rel, kind=Path(rel).suffix.lstrip(".") or "file", relative_path=rel, size_bytes=(job_dir / rel).stat().st_size)
                for rel in [
                    "manifest.json",
                    "storyboard/storyboard.json",
                    "storyboard/narration.md",
                    "storyboard/quality_report.json",
                    "storyboard/provider_usage.json",
                    "timeline/timeline.json",
                    "video/final.mp4",
                    "video/final.srt",
                    "video/final.vtt",
                    "previews/frame_quality.json",
                ]
                if (job_dir / rel).exists()
            ]
            manifest = GenerationManifest(
                job_id=job_id,
                repository_url=job.repository_url,
                owner=job.owner,
                repo=job.repo,
                commit_sha=job.commit_sha or "",
                video_type=job.video_type,
                component_id=job.component_id,
                component_name=job.component_name,
                parent_job_id=job.parent_job_id,
                generation_fingerprint=job.generation_fingerprint,
                character_style=job.character_style,
                voice=job.voice,
                narration_language=job.narration_language,
                status=JobStatus.COMPLETED_WITH_WARNINGS if job.warnings else JobStatus.COMPLETED,
                provider_used=provider_used,
                model_used=model_used,
                is_mock=is_mock,
                architecture_version_status=architecture.version_status.value if architecture else "unavailable",
                deployment_version_status="unknown",
                chapter_count=len(storyboard.chapters) if storyboard else 0,
                scene_count=sum(len(c.scenes) for c in storyboard.chapters) if storyboard else 0,
                narration_word_count=sum(len(s.text.split()) for c in storyboard.chapters for sc in c.scenes for s in sc.narration) if storyboard else 0,
                audio_duration_seconds=float(timeline_payload.get("audio_duration_seconds", 0.0)),
                video_duration_seconds=round(v_dur, 3),
                video_size_bytes=v_size,
                video_resolution=v_res,
                video_fps=v_fps,
                audio_sample_rate=a_sr,
                pipeline_wall_seconds=round(time.monotonic() - t_pipeline, 2),
                render_seconds=render_seconds,
                token_usage=tracker.summarize().model_dump(mode="json"),
                quality_summary=quality_after,
                warnings=job.warnings,
                artifacts=artifacts,
                stage_timings=stage_timings,
            )
            _write_json(job_dir / "manifest.json", manifest.model_dump(mode="json"))
            mark_done(rec, t0, outputs=["manifest.json"], metrics={"video_duration": v_dur, "video_size_bytes": v_size})

            job.status = JobStatus.COMPLETED_WITH_WARNINGS if job.warnings else JobStatus.COMPLETED
            job.current_stage = StageName.FINAL_VERIFICATION
            job.completed_at = _utc_now()
            job.updated_at = _utc_now()
            self.database.save_video_job(job)
            return job

        except asyncio.CancelledError:
            job.status = JobStatus.CANCELLED if self._is_cancelled(job_id) else JobStatus.PAUSED
            job.updated_at = _utc_now()
            for rec in self.database.get_job_stages(job_id):
                if rec.status == StageStatus.RUNNING:
                    rec.status = StageStatus.CANCELLED if job.status == JobStatus.CANCELLED else StageStatus.PENDING
                    rec.completed_at = job.updated_at if job.status == JobStatus.CANCELLED else None
                    self.database.save_job_stage(rec)
            self.database.save_video_job(job)
            raise
        except Exception as exc:
            record_job_failure(self.database, job, exc)
            raise
        finally:
            self.database.release_video_job_lock(job_id, worker_id)

    def _write_narration_md(self, sb: VideoStoryboard, plan: _GlobalNarrativePlan, path: Path) -> None:
        lines = [
            f"# {sb.title}", "",
            f"- **Repository:** `{sb.identity.owner}/{sb.identity.repo}` (commit `{sb.commit_sha}`)",
            f"- **Narrative Thread:** {plan.narrative_thread}",
            f"- **Opening Question:** {plan.opening_question}", "",
            f"> {sb.summary}", "",
        ]
        for ch in sb.chapters:
            lines.append(f"## Chapter {ch.order}: {ch.title}")
            lines.append(f"**Objective:** {ch.learning_objective}")
            lines.append("")
            for sc in ch.scenes:
                for seg in sc.narration:
                    lines.append(seg.text)
                    lines.append("")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
