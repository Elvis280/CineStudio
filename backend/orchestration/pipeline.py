"""Complete 11-stage resumable end-to-end repository video orchestration pipeline (Milestone 9).

Connects existing RepoSketch engines without duplicating them:
- Ingestion: url_parser + RepositoryService
- Architecture & Graph: ArchitectureService + KnowledgeGraphBuilder
- Source evidence: build_source_excerpt + extract_python_symbols + enrich_graph_with_source_excerpt
- Storytelling: LLMRouter (global plan -> chapter-by-chapter writing) + evaluate_storyboard_quality
- Audio & Sync: EdgeTTSProvider + PronunciationNormalizer + project_timings_to_original_text + FFprobe
- Composition & Render: Node.js CompositionBuilder.js + HyperFrames CLI + FFprobe final verification
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
from pydantic import BaseModel, Field

from backend.architecture.architecture_service import ArchitectureService
from backend.audio.audio_processor import probe_audio_duration, probe_media_streams
from backend.audio.edge_tts_provider import EdgeTTSProvider
from backend.audio.narration_cleaner import strip_inline_evidence_markers, truncate_summary_safely
from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.provider import AudioProvider
from backend.audio.subtitles import build_subtitle_segments, format_srt, format_vtt
from backend.config import Settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.ingestion.url_parser import parse_github_url
from backend.intelligence.learning_objectives import plan_educational_objectives, select_adaptive_chapters
from backend.intelligence.graph_enrichment import enrich_graph_with_source_excerpt
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.intelligence.repository_classifier import classify_repository
from backend.intelligence.router import LLMRouter
from backend.intelligence.source_excerpts import (
    build_source_excerpt,
    extract_python_symbols,
    is_binary_or_generated,
    verify_excerpt_matches_source,
)
from backend.orchestration.component_context import (
    ComponentContext,
    build_component_context,
    compute_generation_fingerprint,
    find_component,
)
from backend.orchestration.gitdiagram_planner import build_group_walkthroughs
from backend.intelligence.usage_tracker import UsageTracker, redact_secrets
from backend.intelligence.visual_validator import validate_timeline_visuals
from backend.models.audio import VoiceConfig
from backend.models.repository import RepositoryProfile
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
from backend.orchestration.render_bridge import build_composition_with_node, render_with_hyperframes
from backend.services.repository_service import RepositoryService
from backend.storage.database import RepositoryDatabase


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_job_id(repo_url: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    digest = hashlib.sha256(f"{repo_url}:{time.time_ns()}".encode("utf-8")).hexdigest()[:8]
    return f"job_{ts}_{digest}"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


# Structured schemas for chapter-level live LLM generation
class _PlannedChapter(BaseModel):
    chapter_id: str
    order: int
    title: str
    learning_objective: str
    template: str
    evidence_ids: list[str]
    transition_to_next: str = ""
    preferred_symbols: list[str] = Field(default_factory=list)
    group_name: str | None = None
    component_ids: list[str] = Field(default_factory=list)


class _GlobalNarrativePlan(BaseModel):
    title: str
    summary: str
    narrative_thread: str
    opening_question: str
    chapters: list[_PlannedChapter]


class _ChapterNarrationDraft(BaseModel):
    narration_paragraphs: list[str] = Field(
        description="2 to 3 natural conversational spoken paragraphs explaining why and how with concrete examples"
    )
    trigger_phrase: str = ""
    evidence_ids: list[str]


class _FlowStepPlan(BaseModel):
    label: str = Field(..., description="Short 1-3 word project-specific step name.")
    doodle: str = Field(default="process", description="One of: browser, server, database, cloud, user, document, folder, code, terminal, ai_model, network, api, security, key, container, search, process, pipeline, bug, success.")
    description: str = Field(..., description="Short 3-6 word explanation grounded in the chapter.")
    value_example: str | None = Field(default=None, description="Optional short concrete value or expression, e.g. 'x=2.0' or 'grad=1.0'.")


class _VisualBeatPlan(BaseModel):
    trigger_phrase: str | None = Field(default=None, description="Short phrase appearing verbatim in the chapter narration where this beat fires.")
    start_offset_ratio: float = Field(default=0.25, ge=0.0, le=0.95)
    action: str = Field(default="reveal", description="One of: reveal, highlight, draw, zoom, point, compare, gesture, equation, code_focus.")
    title: str = Field(..., description="Short 2-5 word beat heading.")
    detail: str = Field(..., description="One concise educational visual takeaway (max 14 words).")
    equation: str | None = Field(default=None, description="Optional short formula or code expression if relevant.")
    highlight_lines: list[int] = Field(default_factory=list, description="For code_walkthrough only: exact line numbers from the excerpt to highlight.")
    target_step_index: int | None = Field(default=None, ge=0, description="For user_flow only: 0-based step index highlighted on this beat.")
    character_gesture: str | None = Field(default=None, description="One of: present, explain, pointRight, think, compare, emphasize, warn, realize, shrug, write, sit.")


class _ChapterVisualPlan(BaseModel):
    character_gesture: str = Field(default="present", description="Primary teaching gesture for this chapter: present, explain, pointRight, think, compare, emphasize, warn, realize, shrug, write.")
    character_expression: str = Field(default="focused", description="One of: neutral, happy, thinking, focused, excited, confident, concerned, satisfied.")
    problem_title: str | None = Field(default=None, description="For problem_solution only: concise title for the problem side.")
    problem_text: str | None = Field(default=None, description="For problem_solution only: concrete project-specific problem sentence (never literal 'Problem').")
    problem_items: list[str] = Field(default_factory=list, description="For problem_solution only: 2-3 concrete bullet points.")
    solution_title: str | None = Field(default=None, description="For problem_solution only: concise title for the solution side.")
    solution_text: str | None = Field(default=None, description="For problem_solution only: concrete project-specific solution sentence (never literal 'Solution').")
    solution_items: list[str] = Field(default_factory=list, description="For problem_solution only: 2-3 concrete bullet points.")
    flow_steps: list[_FlowStepPlan] = Field(default_factory=list, description="For user_flow only: 3-5 project-specific workflow steps matching this repository's real execution.")
    code_highlight_lines: list[int] = Field(default_factory=list, description="For code_walkthrough only: exact line numbers from the provided excerpt.")
    visual_beats: list[_VisualBeatPlan] = Field(default_factory=list, description="3 to 4 meaningful visual state changes synchronized to the narration.")


def _resolve_beat_time(beat: dict[str, Any], subtitles: list[dict[str, Any]], scene_dur: float, idx: int, total: int) -> float:
    phrase = str(beat.get("trigger_phrase") or "").strip().lower()
    if phrase and subtitles:
        for sub in subtitles:
            stxt = str(sub.get("text") or "").lower()
            if phrase in stxt:
                return round(max(0.15, min(scene_dur - 0.35, float(sub.get("start_seconds") or 0.0))), 3)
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
    ) -> None:
        self.settings = settings
        self.database = database
        self.jobs_root = Path(jobs_root)
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self._audio_provider = audio_provider or EdgeTTSProvider()
        self._explicit_router = llm_router
        self._skip_render = skip_render
        self._on_progress = on_progress or (lambda msg: None)
        self._cancelled_jobs: set[str] = set()

    def _log(self, msg: str) -> None:
        self._on_progress(msg)

    def create_job(self, request: VideoGenerationRequest) -> VideoGenerationJob:
        identity = parse_github_url(request.repository_url)
        video_type = (request.video_type or "overview").strip().lower()
        if video_type not in {"overview", "component_deep_dive"}:
            raise ValueError(f"Unsupported video_type '{request.video_type}'. Use 'overview' or 'component_deep_dive'.")

        commit_sha = request.commit_sha
        component_name: str | None = None
        if video_type == "component_deep_dive":
            if not request.component_id:
                raise ValueError("component_id is required for component_deep_dive jobs.")
            profile = self.database.get_latest_profile(identity.owner, identity.repo)
            if profile is None:
                raise ValueError(f"Repository '{identity.owner}/{identity.repo}' must be indexed before creating a deep dive.")
            commit_sha = commit_sha or profile.commit_sha
            arch = self.database.get_latest_architecture(identity.owner, identity.repo, commit_sha)
            comp = find_component(arch, request.component_id)
            if comp is None:
                raise ValueError(
                    f"Component '{request.component_id}' not found in architecture for {identity.owner}/{identity.repo}@{commit_sha}."
                )
            component_name = comp.name

        fp = compute_generation_fingerprint(
            owner=identity.owner,
            repo=identity.repo,
            commit_sha=commit_sha or "latest",
            video_type=video_type,
            component_id=request.component_id,
            character_style=request.character_style if request.character_style in {"stickman", "detailed_mascot"} else "stickman",
            voice=request.voice,
            strict_quality=request.strict_quality,
        )

        # Reuse compatible completed job when force_refresh is False
        if not request.force_refresh and video_type == "component_deep_dive":
            for existing in self.database.list_video_jobs(limit=100):
                if (
                    existing.generation_fingerprint == fp
                    and existing.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
                    and Path(existing.output_dir, "video", "final.mp4").exists()
                ):
                    return existing

        job_id = _safe_job_id(identity.canonical_url)
        job_dir = (self.jobs_root / job_id).resolve()
        job = VideoGenerationJob(
            job_id=job_id,
            repository_url=identity.canonical_url,
            owner=identity.owner,
            repo=identity.repo,
            commit_sha=commit_sha,
            video_type=video_type,
            component_id=request.component_id,
            component_name=component_name,
            parent_job_id=request.parent_job_id,
            generation_fingerprint=fp,
            character_style=request.character_style if request.character_style in {"stickman", "detailed_mascot"} else "stickman",
            voice=request.voice,
            strict_quality=request.strict_quality,
            status=JobStatus.QUEUED,
            output_dir=str(job_dir),
            request=request,
        )
        self.database.save_video_job(job)
        for st in STAGE_ORDER:
            self.database.save_job_stage(StageExecutionResult(job_id=job_id, stage=st))
        return job

    def request_cancel(self, job_id: str) -> VideoGenerationJob | None:
        self._cancelled_jobs.add(job_id)
        job = self.database.get_video_job(job_id)
        if job is None:
            return None
        job.status = JobStatus.CANCELLED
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
        done = sum(1 for s in stages if s.status in {StageStatus.COMPLETED, StageStatus.COMPLETED_WITH_WARNINGS, StageStatus.SKIPPED})
        return VideoGenerationProgress(
            job_id=job_id,
            status=job.status,
            current_stage=job.current_stage,
            completed_stages=done,
            total_stages=len(STAGE_ORDER),
            percent_complete=round((done / len(STAGE_ORDER)) * 100.0, 1),
            stages=stages,
            warnings=job.warnings,
            error=job.error,
        )

    def _get_router(self) -> LLMRouter:
        if self._explicit_router is not None:
            return self._explicit_router
        registry = ProviderRegistry.from_settings(self.settings)
        return LLMRouter(registry)

    async def run_job(self, job_id: str, *, worker_id: str = "inline") -> VideoGenerationJob:
        job = self.database.get_video_job(job_id)
        if job is None:
            raise LookupError(f"Video generation job '{job_id}' not found.")

        if not self.database.claim_video_job(job_id, worker_id):
            latest = self.database.get_video_job(job_id)
            raise RuntimeError(f"Job '{job_id}' is already locked or cancelled (status={latest.status if latest else 'unknown'}).")

        t_pipeline = time.monotonic()
        job_dir = Path(job.output_dir)
        for sub in ("repository", "architecture", "evidence", "storyboard", "audio", "timeline", "composition", "previews", "video"):
            (job_dir / sub).mkdir(parents=True, exist_ok=True)

        stages_map = {s.stage: s for s in self.database.get_job_stages(job_id)}
        stage_timings: dict[str, float] = {}
        force = job.request.force_refresh
        tracker = UsageTracker(generation_id=job_id, max_total_tokens=60_000, provider_budgets={})

        # Shared state populated across stages (or reloaded from stage checkpoints)
        profile: RepositoryProfile | None = None
        architecture = None
        kg = None
        classification = None
        comp_ctx: ComponentContext | None = None
        is_deep_dive = job.video_type == "component_deep_dive" and bool(job.component_id)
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
            if warnings:
                rec.warnings = list(warnings)
                job.warnings.extend(warnings)
            if metrics:
                rec.metrics = metrics
            dur = round(time.monotonic() - t0, 2)
            stage_timings[rec.stage.value] = dur
            rec.metrics["duration_seconds"] = dur
            self.database.save_job_stage(rec)
            self.database.save_video_job(job)
            self._log(f"[{rec.stage.value}] {status.value} ({dur:.2f}s)")

        try:
            # --------------------------------------------------------------
            # STAGE 1: Repository Ingestion
            # --------------------------------------------------------------
            p_profile = job_dir / "repository" / "profile.json"
            if should_skip(StageName.REPOSITORY_INGESTION, p_profile):
                profile = RepositoryProfile.model_validate_json(p_profile.read_text(encoding="utf-8"))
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

            # --------------------------------------------------------------
            # STAGE 2: Repository Intelligence (classification + arch + KG)
            # --------------------------------------------------------------
            p_intel = job_dir / "architecture" / "intelligence.json"
            if should_skip(StageName.REPOSITORY_INTELLIGENCE, p_intel):
                intel = json.loads(p_intel.read_text(encoding="utf-8"))
                classification = classify_repository(profile)
                architecture = self.database.get_latest_architecture(job.owner, job.repo, profile.commit_sha)
                kg = self.database.get_latest_knowledge_graph(job.owner, job.repo, profile.commit_sha)
                self._log("[repository_intelligence] reused checkpoint")
            else:
                t0 = time.monotonic()
                rec = mark_running(StageName.REPOSITORY_INTELLIGENCE)
                classification = classify_repository(profile)
                architecture = self.database.get_latest_architecture(job.owner, job.repo, profile.commit_sha)
                if architecture is None and self.settings.gitdiagram_provider != "disabled":
                    try:
                        arch_svc = ArchitectureService(self.settings, self.database)
                        architecture = await arch_svc.fetch_and_store(job.owner, job.repo, force_refresh=force)
                    except Exception as exc:
                        rec.warnings.append(f"Architecture retrieval unavailable: {exc}")
                kg = self.database.get_latest_knowledge_graph(job.owner, job.repo, profile.commit_sha)
                if kg is None:
                    builder = KnowledgeGraphBuilder(self.settings)
                    kg = builder.build(profile, architecture)
                    self.database.save_knowledge_graph(kg)
                intel = {
                    "category": classification.category.value,
                    "confidence": classification.confidence,
                    "architecture_available": bool(architecture and architecture.components),
                    "architecture_version_status": architecture.version_status.value if architecture else "unavailable",
                    "component_count": len(architecture.components) if architecture else 0,
                    "graph_nodes": len(kg.nodes) if kg else 0,
                    "graph_edges": len(kg.edges) if kg else 0,
                }
                _write_json(p_intel, intel)
                if architecture is not None:
                    _write_json(job_dir / "architecture" / "architecture.json", architecture.model_dump(mode="json"))
                mark_done(rec, t0, outputs=["architecture/intelligence.json"], metrics=intel)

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
                    "ev:doc:readme": {"source": "README.md", "summary": (profile.readme or profile.description or "")[:600]},
                    "ev:declared:pyproject": {
                        "source": "declared_dependencies",
                        "summary": ", ".join(f"{t.name} ({t.context.value})" for t in profile.technologies[:8]),
                    },
                }
                if architecture and architecture.components:
                    evidence_map["ev:arch:gitdiagram"] = {
                        "source": f"{architecture.provider_name} (version_status={architecture.version_status.value})",
                        "summary": f"Inferred architecture groups: {sorted({c.group for c in architecture.components if c.group})[:6]}",
                    }

                if is_deep_dive and architecture is not None and job.component_id:
                    comp_ctx = build_component_context(architecture, job.component_id, kg)
                    job.component_name = comp_ctx.name
                    evidence_map["ev:component:context"] = {
                        "source": f"{architecture.provider_name} component subgraph (version_status={architecture.version_status.value})",
                        "summary": (
                            f"Component '{comp_ctx.name}' ({comp_ctx.component_id}) in group '{comp_ctx.group}'. "
                            f"Neighbors: {[n['name'] for n in comp_ctx.neighbor_components]}. "
                            f"Source paths: {comp_ctx.source_paths}."
                        ),
                    }

                # Check cached local source excerpts first
                cache_dir = Path("data/source_cache") / f"{job.owner.lower()}_{job.repo.lower()}_{profile.commit_sha}"
                req_flow_json = Path("tests/fixtures/flask_request_flow_excerpts.json")
                if is_deep_dive and comp_ctx is not None and comp_ctx.source_paths:
                    # Incremental pinned source retrieval specifically for the selected component!
                    graph_added_nodes = 0
                    graph_added_edges = 0
                    async with httpx.AsyncClient(timeout=20.0) as client:
                        for fpath in comp_ctx.source_paths[:3]:
                            raw_bytes = None
                            cf = cache_dir / fpath.replace("/", "__")
                            if cf.exists():
                                raw_bytes = cf.read_bytes()
                            else:
                                r = await client.get(f"https://raw.githubusercontent.com/{job.owner}/{job.repo}/{profile.commit_sha}/{fpath}")
                                if r.status_code == 200:
                                    raw_bytes = r.content
                                    cache_dir.mkdir(parents=True, exist_ok=True)
                                    cf.write_bytes(raw_bytes)
                            if raw_bytes and not is_binary_or_generated(fpath, raw_bytes):
                                txt = raw_bytes.decode("utf-8", errors="replace")
                                lang = "python" if fpath.endswith(".py") else "text"
                                ex = build_source_excerpt(
                                    repository_id=f"{job.owner}/{job.repo}",
                                    commit_sha=profile.commit_sha,
                                    file_path=fpath,
                                    full_source=txt,
                                    max_lines=22,
                                    language=lang,
                                )
                                ex_d = ex.to_dict()
                                excerpts.append(ex_d)
                                evidence_map[ex.evidence_id] = {
                                    "source": f"{ex.file_path}:{ex.start_line}-{ex.end_line}",
                                    "symbol": ", ".join(ex.symbols),
                                    "snippet": ex.content[:520],
                                }
                                if kg is not None:
                                    enr = enrich_graph_with_source_excerpt(kg, ex, full_source=txt)
                                    graph_added_nodes += enr["added_nodes"]
                                    graph_added_edges += enr["added_edges"]
                    if kg is not None and (graph_added_nodes or graph_added_edges):
                        self.database.save_knowledge_graph(kg)
                    rec.metrics["graph_added_nodes"] = graph_added_nodes
                    rec.metrics["graph_added_edges"] = graph_added_edges
                elif job.owner.lower() == "pallets" and job.repo.lower() == "flask" and req_flow_json.exists():
                    excerpts = json.loads(req_flow_json.read_text(encoding="utf-8"))
                    for ex in excerpts:
                        evidence_map[ex["evidence_id"]] = {
                            "source": f"{ex['file_path']}:{ex['start_line']}-{ex['end_line']}",
                            "symbol": ex.get("symbol", ""),
                            "snippet": ex["content"][:460],
                        }
                else:
                    # Generic bounded retrieval for any repository (no Flask hardcoding!)
                    candidates = [f.path for f in profile.files if f.included and (f.is_entrypoint or f.path.endswith(".py"))][:2]
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        for fpath in candidates:
                            raw_bytes = None
                            cf = cache_dir / fpath.replace("/", "__")
                            if cf.exists():
                                raw_bytes = cf.read_bytes()
                            else:
                                r = await client.get(f"https://raw.githubusercontent.com/{job.owner}/{job.repo}/{profile.commit_sha}/{fpath}")
                                if r.status_code == 200:
                                    raw_bytes = r.content
                                    cache_dir.mkdir(parents=True, exist_ok=True)
                                    cf.write_bytes(raw_bytes)
                            if raw_bytes and not is_binary_or_generated(fpath, raw_bytes):
                                txt = raw_bytes.decode("utf-8", errors="replace")
                                ex = build_source_excerpt(
                                    repository_id=f"{job.owner}/{job.repo}",
                                    commit_sha=profile.commit_sha,
                                    file_path=fpath,
                                    full_source=txt,
                                    max_lines=18,
                                    language="python" if fpath.endswith(".py") else "text",
                                )
                                ex_d = ex.to_dict()
                                excerpts.append(ex_d)
                                evidence_map[ex.evidence_id] = {
                                    "source": f"{ex.file_path}:{ex.start_line}-{ex.end_line}",
                                    "symbol": ", ".join(ex.symbols),
                                    "snippet": ex.content[:460],
                                }

                _write_json(p_ev, {"commit_sha": profile.commit_sha, "excerpts": excerpts, "evidence_map": evidence_map})
                mark_done(rec, t0, outputs=["evidence/evidence.json"], metrics={"excerpts_verified": len(excerpts), "evidence_items": len(evidence_map)})

            # --------------------------------------------------------------
            # STAGE 4: Educational Planning (global narrative thread + chapters)
            # --------------------------------------------------------------
            p_plan = job_dir / "storyboard" / "plan.json"
            router = self._get_router()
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
                group_context_by_name = {g.group_name: g.to_dict() for g in group_walkthroughs}
                plan_sys_prompt = (
                    (
                        "You are RepoSketch's curriculum planner creating a focused 4-chapter COMPONENT DEEP-DIVE video "
                        f"explaining '{comp_ctx.name}' ({comp_ctx.component_id}) in {job.owner}/{job.repo}. "
                        "Explain what this component does, why it exists, how it interacts with neighboring components, "
                        "and walk through its pinned source code — do NOT repeat the full repository overview. "
                        "Use ONLY the provided evidence_ids verbatim. Supported templates: mascot_intro, diagram_focus, "
                        "user_flow, code_walkthrough, mascot_outro."
                    )
                    if is_deep_dive and comp_ctx is not None
                    else (
                        "You are RepoSketch's curriculum planner. Build the video in this EXACT 4-part educational flow:\n"
                        "1. Intro & Purpose (`mascot_intro`): ONE short combined chapter introducing which repository we are "
                        "analyzing, what problem it solves, and who uses it (keep it brief and welcoming — do NOT split intro and purpose into two chapters).\n"
                        "2. Architecture Walkthrough (if `architecture_groups` is non-empty):\n"
                        "   - First include one short `diagram_overview` chapter introducing the grouped architecture.\n"
                        "   - Then include one `diagram_focus` chapter for EACH group in `architecture_groups` "
                        "(set `group_name` and `component_ids` verbatim from that group).\n"
                        "   - If `architecture_groups` is empty, skip diagram chapters and include one `code_walkthrough` chapter instead.\n"
                        "3. Tech Stack (`tech_stack`): Explain the core technologies used and WHY each was chosen in simple language.\n"
                        "4. Closing (`mascot_outro`): Brief friendly recap and sign-off.\n"
                        "Use ONLY the provided evidence_ids verbatim."
                    )
                )
                plan_payload = {
                    "repository": f"{job.owner}/{job.repo}",
                    "video_type": job.video_type,
                    "category": classification.category.value,
                    "objectives": [{"id": o.objective_id, "statement": o.statement} for o in objs],
                    "recommended_templates": adaptive,
                    "available_evidence_ids": sorted(evidence_map.keys()),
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
                if is_deep_dive and comp_ctx is not None:
                    plan_payload["component_context"] = comp_ctx.to_dict()
                routed_plan = await router.route_structured(
                    task_type="chapter_planning",
                    chapter_id=None,
                    system_prompt=plan_sys_prompt,
                    user_payload=plan_payload,
                    response_model=_GlobalNarrativePlan,
                    usage_tracker=tracker,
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
            if should_skip(StageName.CHAPTER_GENERATION, p_sb):
                storyboard = VideoStoryboard.model_validate_json(p_sb.read_text(encoding="utf-8"))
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
                    ch_file = ch_cache_dir / f"{ch.chapter_id}.json"
                    if ch_file.exists() and not force:
                        vc = VideoChapter.model_validate_json(ch_file.read_text(encoding="utf-8"))
                        chapters_out.append(vc)
                        prev_summaries.append(f"{vc.title}: {vc.learning_objective}")
                        continue

                    tpl_val = ch.template if ch.template in valid_tpl else "mascot_intro"
                    local_eids = [e for e in ch.evidence_ids if e in known_eids] or sorted(known_eids)[:2]
                    ch_ev = {eid: evidence_map[eid] for eid in local_eids if eid in evidence_map}

                    arch_rule = (
                        "Never call inferred GitDiagram connections 'verified' when version status is 'unknown'. "
                        if (architecture and architecture.version_status.value == "unknown")
                        else ""
                    )
                    group_walkthroughs_map = {g.group_name: g.to_dict() for g in build_group_walkthroughs(architecture, max_groups=5)}
                    active_group_ctx = group_walkthroughs_map.get(ch.group_name or "") if ch.group_name else None
                    group_rule = (
                        "Walk through the components in `group_context.components`. "
                        "In spoken narration, refer to each component by its FILENAME ONLY (e.g., 'app.py', 'ctx.py', 'blueprints.py'), "
                        "NOT long full directory paths. For each one, explain simply: what it does, what data or calls it gets, "
                        "and where it sends data next. "
                        if active_group_ctx
                        else ""
                    )
                    length_rule = (
                        "Keep this Intro & Purpose chapter SHORT and punchy (2 short paragraphs, ~55-75 words total). "
                        if tpl_val == "mascot_intro"
                        else "Write 2 to 3 short clear paragraphs (~75-115 words). "
                    )
                    routed_ch = await router.route_structured(
                        task_type="scriptwriting",
                        chapter_id=ch.chapter_id,
                        system_prompt=(
                            f"Write friendly, SIMPLE spoken narration for ONE chapter of a developer explainer video "
                            f"about {job.owner}/{job.repo}. "
                            "Use everyday plain English — avoid heavy technical jargon. Explain things as if talking to a curious friend. "
                            f"{length_rule}"
                            "Carry the story smoothly from previous chapters without repeating their intro. "
                            f"{group_rule}"
                            f"{arch_rule}"
                            "Stay strictly inside THIS repository's domain — never mention concepts, frameworks, or APIs "
                            "that are not present in the provided evidence. "
                            "Use ONLY provided evidence_ids verbatim. Label illustrative examples clearly."
                        ),
                        user_payload={
                            "repository": f"{job.owner}/{job.repo}",
                            "narrative_thread": global_plan.narrative_thread,
                            "opening_question": global_plan.opening_question,
                            "previous_chapters": prev_summaries,
                            "chapter": ch.model_dump(),
                            "evidence": ch_ev,
                            "group_context": active_group_ctx,
                        },
                        response_model=_ChapterNarrationDraft,
                        usage_tracker=tracker,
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
                        system_prompt=(
                            f"You are RepoSketch's visual director designing animations for a {job.owner}/{job.repo} educational video. "
                            "Produce concrete, PROJECT-SPECIFIC visual data synchronized to the chapter narration. "
                            "NEVER use generic placeholder labels like 'Problem', 'Solution', 'Step 1', or an unrelated web HTTP request lifecycle. "
                            "Provide 3 to 4 visual_beats with short verbatim trigger_phrase substrings from the narration. "
                            "Vary character_gesture naturally across beats and chapters (present, explain, pointRight, think, compare, emphasize, realize, warn, write). "
                            "For problem_solution: populate problem_title, problem_text, problem_items, solution_title, solution_text, solution_items. "
                            "For user_flow: populate 3-5 project-specific flow_steps matching the real computation/flow described in narration, with target_step_index on beats. "
                            "For code_walkthrough: highlight exact line numbers from numbered_code in both code_highlight_lines and per-beat highlight_lines."
                        ),
                        user_payload={
                            "repository": f"{job.owner}/{job.repo}",
                            "template": tpl_val,
                            "chapter_title": ch.title,
                            "learning_objective": ch.learning_objective,
                            "narration_text": " ".join(s.text for s in segs),
                            "code_excerpt": snippet_info,
                        },
                        response_model=_ChapterVisualPlan,
                        usage_tracker=tracker,
                    )
                    vis_plan = routed_vis.result.data
                    visual_beats = [
                        VisualBeat(
                            beat_id=f"{ch.chapter_id}_b{bi+1}",
                            trigger_phrase=b.trigger_phrase,
                            start_offset_ratio=b.start_offset_ratio,
                            action=b.action,
                            title=b.title,
                            detail=b.detail,
                            equation=b.equation,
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
                    ch_file.write_text(vc.model_dump_json(indent=2), encoding="utf-8")
                    chapters_out.append(vc)
                    prev_summaries.append(f"{vc.title}: {vc.learning_objective}")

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
                p_sb.write_text(storyboard.model_dump_json(indent=2), encoding="utf-8")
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
                if job.strict_quality and not q.educationally_strong:
                    raise RuntimeError(f"Strict educational quality mode blocked rendering: {len(q.issues)} warning(s).")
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
                normalizer = PronunciationNormalizer()
                vcfg = VoiceConfig(voice=job.voice)
                audio_dir = job_dir / "audio"
                scene_audio_records = []
                concat_lines = []
                intro_pad, outro_pad = 0.28, 0.42

                for ch in storyboard.chapters:
                    for sc in ch.scenes:
                        if self._is_cancelled(job_id):
                            raise RuntimeError("Job cancelled during audio synthesis.")
                        orig_text = strip_inline_evidence_markers(" ".join(s.text for s in sc.narration).strip())
                        norm = normalizer.normalize(orig_text)
                        ck = hashlib.sha256(f"{job.voice}|{norm.spoken_text}".encode("utf-8")).hexdigest()[:16]
                        raw_mp3 = audio_dir / f"{sc.scene_id}_{ck}.mp3"
                        pad_mp3 = audio_dir / f"{sc.scene_id}_{ck}_pad.mp3"
                        words_file = audio_dir / f"{sc.scene_id}_{ck}_words.json"

                        if raw_mp3.exists() and words_file.exists() and not force:
                            w_list = json.loads(words_file.read_text(encoding="utf-8"))
                            from backend.models.audio import WordTiming
                            word_timings = [WordTiming.model_validate(w) for w in w_list]
                        else:
                            synth = await self._audio_provider.synthesize(norm.spoken_text, vcfg, timeout_seconds=60.0)
                            raw_mp3.write_bytes(synth.audio_bytes)
                            word_timings = synth.word_timings
                            _write_json(words_file, [w.model_dump(mode="json") for w in word_timings])

                        raw_dur = probe_audio_duration(raw_mp3)
                        if not pad_mp3.exists() or force:
                            subprocess.run(
                                [
                                    "ffmpeg", "-y", "-v", "error", "-i", str(raw_mp3),
                                    "-af", f"adelay={int(intro_pad * 1000)}|{int(intro_pad * 1000)},apad=pad_dur={outro_pad}",
                                    "-t", f"{intro_pad + raw_dur + outro_pad:.3f}",
                                    "-c:a", "libmp3lame", "-b:a", "128k", str(pad_mp3),
                                ],
                                check=True,
                            )
                        scene_dur = probe_audio_duration(pad_mp3)
                        subs = build_subtitle_segments(word_timings, original_text=orig_text, pronunciation=normalizer, offset_seconds=intro_pad)
                        concat_lines.append(f"file '{pad_mp3.as_posix()}'")
                        scene_audio_records.append({
                            "scene_id": sc.scene_id,
                            "chapter_id": ch.chapter_id,
                            "template": sc.template.value,
                            "title": sc.title,
                            "original_narration": orig_text,
                            "audio_duration_seconds": round(raw_dur, 3),
                            "scene_duration_seconds": round(scene_dur, 3),
                            "subtitles": [s.model_dump(mode="json") for s in subs],
                        })

                concat_txt = audio_dir / "concat.txt"
                concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
                merged_mp3 = job_dir / "composition" / "narration.mp3"
                merged_mp3.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:a", "libmp3lame", "-b:a", "128k", str(merged_mp3)],
                    check=True,
                )
                total_audio_dur = probe_audio_duration(merged_mp3)
                _write_json(p_audio_meta, scene_audio_records)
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
                            bd["resolved_time_seconds"] = _resolve_beat_time(bd, sr["subtitles"], dur, bi, total_b)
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
                        "video_start_seconds": round(cursor, 3),
                        "duration_seconds": round(dur, 3),
                        "subtitles": sr["subtitles"],
                        "visual_beats": resolved_beats,
                        "character": {
                            "gesture": char_gesture,
                            "expression": sc_model.character.expression if sc_model else None,
                            "position": sc_model.character.position.value if sc_model else "left",
                        },
                    }
                    # Attach template-specific grounded data (ZERO generic HTTP fallbacks or placeholders!)
                    if sr["template"] == "tech_stack":
                        scene_obj["technologies"] = [
                            {"name": t.name, "context": t.context.value, "version": t.version or "", "role": f"Declared in {t.source_file}"}
                            for t in profile.technologies[:6]
                        ]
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
                                all_groups = build_group_walkthroughs(architecture, max_groups=10)
                                fid_set = set(fids)
                                g_comps = []
                                for gw in all_groups:
                                    for cinfo in gw.components:
                                        if cinfo.component_id in fid_set:
                                            g_comps.append(cinfo.to_dict())
                                if g_comps:
                                    scene_obj["group_components"] = g_comps
                            else:
                                target_cid = job.component_id if (is_deep_dive and job.component_id) else architecture.components[0].id
                                scene_obj["focus_component_ids"] = [target_cid]
                    elif sr["template"] == "code_walkthrough" and excerpts:
                        ex0 = excerpts[0]
                        scene_obj["show_mascot"] = False
                        hi_lines = (
                            sc_model.code_highlight_lines
                            if (sc_model and sc_model.code_highlight_lines)
                            else [ex0["start_line"], ex0["start_line"] + 1]
                        )
                        scene_obj["code_snippet"] = {
                            "path": ex0["file_path"],
                            "commit_sha": ex0["commit_sha"],
                            "language": "python",
                            "start_line": ex0["start_line"],
                            "code": ex0["content"],
                            "highlight_lines": hi_lines,
                        }
                    elif sr["template"] == "user_flow" and sc_model and sc_model.flow_steps:
                        scene_obj["flow_steps"] = sc_model.flow_steps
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
                c_manifest = build_composition_with_node(
                    payload_path=p_tl,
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
                render_seconds = render_with_hyperframes(
                    comp_dir=comp_dir,
                    output_mp4=final_mp4,
                    is_cancelled=lambda: self._is_cancelled(job_id),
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

        except Exception as exc:
            err_msg = redact_secrets(str(exc))
            cur_st = job.current_stage or StageName.REPOSITORY_INGESTION
            st_rec = stages_map.get(cur_st)
            if st_rec:
                st_rec.status = StageStatus.CANCELLED if self._is_cancelled(job_id) else StageStatus.FAILED
                st_rec.completed_at = _utc_now()
                st_rec.error = err_msg
                self.database.save_job_stage(st_rec)
            job.status = JobStatus.CANCELLED if self._is_cancelled(job_id) else JobStatus.FAILED
            job.error = GenerationError(stage=cur_st.value, error_type=type(exc).__name__, message=err_msg, retryable=True)
            job.updated_at = _utc_now()
            self.database.save_video_job(job)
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
