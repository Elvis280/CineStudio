"""Orchestrates bounded storytelling generation, multi-provider routing, checkpoints, and caching."""

from __future__ import annotations

import hashlib
import time
from dataclasses import asdict
from pathlib import Path

import httpx
from pydantic import BaseModel

from backend.config import Settings
from backend.intelligence.capabilities import TaskType
from backend.intelligence.checkpoint_manager import CheckpointManager
from backend.intelligence.context_builder import ContextBuilder
from backend.intelligence.learning_objectives import plan_educational_objectives, select_adaptive_chapters
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.intelligence.provider import (
    PROMPT_VERSION,
    LLMNotConfiguredError,
    LLMProvider,
    LLMProviderError,
)
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.providers.mock_provider import MockLLMProvider
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider
from backend.intelligence.router import LLMRouter
from backend.intelligence.source_retriever import SourceRetriever
from backend.intelligence.storyboard_validator import validate_storyboard
from backend.intelligence.usage_tracker import UsageTracker, redact_secrets
from backend.intelligence.visual_director import resolve_scene_templates
from backend.models.generation import (
    GenerationMode,
    GenerationRecord,
    GenerationRequest,
    GenerationStatus,
    GenerationSummary,
)
from backend.models.storyboard import (
    AssetReference,
    AssetStatus,
    ChapterPlan,
    NarrationSegment,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
)
from backend.storage.database import RepositoryDatabase

_PROMPTS_DIR = Path(__file__).parent / "prompts"


class _NarrationBundle(BaseModel):
    segments: list[NarrationSegment]


def _load_prompt(filename: str) -> str:
    path = _PROMPTS_DIR / filename
    return path.read_text(encoding="utf-8") if path.exists() else ""


def build_llm_provider(
    settings: Settings,
    *,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> LLMProvider:
    """Instantiate a single explicitly configured LLM provider. Never silently falls back to mock."""
    if settings.llm_provider == "mock":
        return MockLLMProvider()
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(settings, transport=llm_transport)
    raise LLMNotConfiguredError(
        "No single LLM provider configured. Set LLM_PROVIDER=router, LLM_PROVIDER=openai_compatible, "
        "or explicitly LLM_PROVIDER=mock for development/testing."
    )


class GenerationService:
    """Coordinates evidence-grounded storyboard generation with routing, accounting, and checkpoints."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        github_transport: httpx.AsyncBaseTransport | None = None,
        llm_transport: httpx.AsyncBaseTransport | None = None,
        llm_provider: LLMProvider | None = None,
        llm_router: LLMRouter | None = None,
        router_transports: dict[str, httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self._settings = settings
        self._database = database
        self._github_transport = github_transport
        self._llm_transport = llm_transport
        self._explicit_provider = llm_provider
        self._explicit_router = llm_router
        self._router_transports = router_transports
        self._checkpoints = CheckpointManager(database)

    def _resolve_router_or_provider(self) -> tuple[LLMRouter | None, LLMProvider | None]:
        if self._explicit_router is not None:
            return self._explicit_router, None
        if self._explicit_provider is not None:
            return None, self._explicit_provider
        if self._settings.llm_provider == "router":
            registry = ProviderRegistry.from_settings(
                self._settings, transports=self._router_transports
            )
            return LLMRouter(registry), None
        return None, build_llm_provider(self._settings, llm_transport=self._llm_transport)

    async def generate(
        self,
        owner: str,
        repo: str,
        request: GenerationRequest,
        *,
        resume: bool = False,
    ) -> GenerationRecord:
        profile = self._database.get_latest_profile(owner, repo)
        if profile is None:
            raise LookupError(
                f"Repository '{owner}/{repo}' must be indexed before generating storyboards."
            )

        kg = self._database.get_latest_knowledge_graph(owner, repo, profile.commit_sha)
        if kg is None:
            raise LookupError(
                f"Knowledge graph for '{owner}/{repo}' must be built before generating storyboards."
            )

        architecture = self._database.get_latest_architecture(owner, repo, profile.commit_sha)
        router, single_provider = self._resolve_router_or_provider()

        if request.mode == GenerationMode.COMPONENT_DEEP_DIVE and not request.component_id:
            raise ValueError("component_id is required when mode is COMPONENT_DEEP_DIVE.")

        retriever = SourceRetriever(self._settings, github_transport=self._github_transport)
        context_builder = ContextBuilder(self._settings, retriever)
        context = await context_builder.build(
            profile,
            kg,
            architecture,
            mode=request.mode,
            component_id=request.component_id,
            fetch_source=True,
        )

        # Milestone 8.1 production integration: explicit educational objectives & adaptive chapter selection
        has_arch = architecture is not None and bool(architecture.components)
        has_src = bool(context.source_files)
        objectives = plan_educational_objectives(
            repo_name=f"{profile.identity.owner}/{profile.identity.repo}",
            category=context.classification.category.value,
            has_architecture=has_arch,
            has_source_excerpts=has_src,
            has_usable_screenshots=False,
        )
        adaptive_chapters = select_adaptive_chapters(
            category=context.classification.category.value,
            has_architecture=has_arch,
            has_source_excerpts=has_src,
            has_usable_screenshots=False,
        )
        context.payload["educational_objectives"] = [
            {"id": o.objective_id, "category": o.category, "statement": o.statement}
            for o in objectives
        ]
        context.payload["recommended_chapter_structure"] = adaptive_chapters

        # Metadata descriptors (never include API keys)
        if router is not None:
            provider_label = "router"
            model_label = "multi-provider"
            is_mock = False
            provider_availability = router.registry.availability_snapshot()
            task_routing = router.registry.routing_snapshot()
            global_token_limit = min(
                self._settings.max_total_tokens_per_generation,
                router.registry.config.budgets.max_total_tokens_per_generation,
            )
            provider_budgets = {
                name: pcfg.max_tokens_per_generation
                for name, pcfg in router.registry.config.providers.items()
            }
        else:
            assert single_provider is not None
            provider_label = single_provider.provider_name
            model_label = single_provider.model_name
            is_mock = single_provider.is_mock
            provider_availability = {
                provider_label: {
                    "enabled": True,
                    "adapter": provider_label,
                    "model": model_label,
                    "available": True,
                    "reason": None,
                }
            }
            task_routing = {
                t.value: {"primary": provider_label, "fallbacks": []} for t in TaskType
            }
            global_token_limit = self._settings.max_total_tokens_per_generation
            provider_budgets = {}

        storyboard_id = _make_storyboard_id(
            owner=profile.identity.owner,
            repo=profile.identity.repo,
            commit_sha=profile.commit_sha,
            mode=request.mode,
            component_id=request.component_id,
            provider_name=provider_label,
            model_name=model_label,
            prompt_version=PROMPT_VERSION,
            context_fingerprint=context.context_fingerprint,
        )

        if not request.force_refresh and not resume:
            cached = self._database.get_generation_record(storyboard_id)
            if cached is not None and cached.status in {
                GenerationStatus.COMPLETE,
                GenerationStatus.PARTIAL,
            }:
                return cached.model_copy(update={"from_cache": True})

        usage_tracker = UsageTracker(
            generation_id=storyboard_id,
            max_total_tokens=global_token_limit,
            provider_budgets=provider_budgets,
        )
        fallback_history: list[dict] = []
        providers_used: list[dict[str, str]] = []
        providers_used_seen: set[tuple[str, str, str]] = set()
        resumed_any = False

        def record_provider_used(stage: str, p_name: str, m_name: str) -> None:
            key = (stage, p_name, m_name)
            if key not in providers_used_seen:
                providers_used_seen.add(key)
                providers_used.append({"stage": stage, "provider": p_name, "model": m_name})

        start_time = time.monotonic()
        llm_calls_used = 0
        limitations = list(context.limitations)
        if is_mock:
            limitations.append(
                "Generated using the deterministic MOCK provider (is_mock=true); "
                "no real LLM was called."
            )

        chapter_plan: ChapterPlan | None = None
        video_chapters: list[VideoChapter] = []
        unresolved_assets: list[AssetReference] = []
        evidence_ids_used: set[str] = set()
        partial = context.partial

        async def call_stage(
            task_type: TaskType,
            chapter_id: str | None,
            system_prompt: str,
            payload: dict,
            model_cls: type[BaseModel],
        ):
            nonlocal llm_calls_used
            if router is not None:
                routed = await router.route_structured(
                    task_type=task_type.value,
                    chapter_id=chapter_id,
                    system_prompt=system_prompt,
                    user_payload=payload,
                    response_model=model_cls,
                    usage_tracker=usage_tracker,
                )
                fallback_history.extend(asdict(ev) for ev in routed.fallback_events)
                llm_calls_used += 1
                return routed.result
            assert single_provider is not None
            res = await single_provider.generate_structured_with_meta(
                task_name=task_type.value,
                system_prompt=system_prompt,
                user_payload=payload,
                response_model=model_cls,
                max_retries=self._settings.llm_max_retries,
            )
            usage_tracker.reconcile_and_record(
                provider=res.provider_name,
                model=res.model_name,
                task_type=task_type.value,
                chapter_id=chapter_id,
                estimated_tokens=0,
                raw_usage=res.raw_usage,
                reasoning_included_in_total=res.reasoning_included_in_total,
                latency_ms=res.latency_ms,
                retry_count=res.retry_count,
                status="success",
            )
            llm_calls_used += 1
            return res

        try:
            # 1. Chapter planning (check checkpoint first on resume)
            chk_plan = self._checkpoints.load(
                generation_id=storyboard_id,
                stage="chapter_plan",
                chapter_id=None,
                scene_id=None,
                context_fingerprint=context.context_fingerprint,
                prompt_version=PROMPT_VERSION,
                model_cls=ChapterPlan,
            ) if resume else None

            if chk_plan is not None:
                chapter_plan, p_name, m_name = chk_plan
                resumed_any = True
                record_provider_used("chapter_planning", p_name, m_name)
            else:
                if llm_calls_used >= self._settings.max_llm_calls_per_generation:
                    raise LLMProviderError("Exceeded MAX_LLM_CALLS_PER_GENERATION before chapter planning.")
                prompt_file = (
                    "component_planner.md"
                    if context.mode == GenerationMode.COMPONENT_DEEP_DIVE
                    else "overview_planner.md"
                )
                plan_res = await call_stage(
                    TaskType.CHAPTER_PLANNING,
                    None,
                    _load_prompt(prompt_file),
                    context.payload,
                    ChapterPlan,
                )
                chapter_plan = plan_res.data
                record_provider_used("chapter_planning", plan_res.provider_name, plan_res.model_name)
                self._checkpoints.save(
                    generation_id=storyboard_id,
                    stage="chapter_plan",
                    chapter_id=None,
                    scene_id=None,
                    context_fingerprint=context.context_fingerprint,
                    prompt_version=PROMPT_VERSION,
                    provider_name=plan_res.provider_name,
                    model_name=plan_res.model_name,
                    payload=chapter_plan,
                )

            # 2. Separate scriptwriting and visual_direction stages per scene
            sw_prompt = _load_prompt("scriptwriter.md")
            vd_prompt = _load_prompt("visual_director.md")

            for planned in chapter_plan.chapters:
                if (time.monotonic() - start_time) > self._settings.max_generation_seconds:
                    partial = True
                    limitations.append(
                        f"Stopped generation at MAX_GENERATION_SECONDS={self._settings.max_generation_seconds}."
                    )
                    break

                templates = resolve_scene_templates(
                    planned.suggested_templates,
                    architecture_available=bool(context.payload.get("architecture_available")),
                    has_deployed_app_evidence=context.classification.has_deployed_app_evidence,
                )
                scenes: list[VideoScene] = []

                for idx, tmpl in enumerate(templates):
                    scene_id = f"{planned.chapter_id}_s{idx + 1}"

                    # Check scene checkpoint on resume
                    chk_scene = self._checkpoints.load(
                        generation_id=storyboard_id,
                        stage="scene",
                        chapter_id=planned.chapter_id,
                        scene_id=scene_id,
                        context_fingerprint=context.context_fingerprint,
                        prompt_version=PROMPT_VERSION,
                        model_cls=VideoScene,
                    ) if resume else None

                    if chk_scene is not None:
                        scene, p_name, m_name = chk_scene
                        resumed_any = True
                        record_provider_used("visual_direction", p_name, m_name)
                    else:
                        if llm_calls_used >= self._settings.max_llm_calls_per_generation:
                            partial = True
                            limitations.append(
                                f"Stopped scene generation at MAX_LLM_CALLS_PER_GENERATION="
                                f"{self._settings.max_llm_calls_per_generation}."
                            )
                            break

                        # Stage A: Scriptwriting (separate task so it can route to Gemini)
                        narration_segments: list[NarrationSegment] = []
                        chk_nar = self._checkpoints.load(
                            generation_id=storyboard_id,
                            stage="narration",
                            chapter_id=planned.chapter_id,
                            scene_id=scene_id,
                            context_fingerprint=context.context_fingerprint,
                            prompt_version=PROMPT_VERSION,
                            model_cls=_NarrationBundle,
                        ) if resume else None

                        if chk_nar is not None:
                            bundle, np_name, nm_name = chk_nar
                            narration_segments = bundle.segments
                            resumed_any = True
                            record_provider_used("scriptwriting", np_name, nm_name)
                        else:
                            script_payload = {
                                "repository": context.payload["repository"],
                                "description": context.payload["description"],
                                "scene_id": scene_id,
                                "chapter_id": planned.chapter_id,
                                "chapter_title": planned.title,
                                "learning_objective": planned.learning_objective,
                                "explanation_scope": planned.explanation_scope,
                                "template": tmpl.value,
                                "evidence_ids": planned.required_evidence_ids or context.payload["evidence_ids"][:6],
                                "core_technologies": context.payload["core_technologies"][:8],
                                "components": context.payload["components"][:6],
                                "source_files": context.payload["source_files"][:3],
                                "architecture_version_status": context.payload["architecture_version_status"],
                            }
                            if router is not None:
                                script_res = await call_stage(
                                    TaskType.SCRIPTWRITING,
                                    planned.chapter_id,
                                    sw_prompt,
                                    script_payload,
                                    _NarrationBundle,
                                )
                                narration_segments = script_res.data.segments
                                record_provider_used("scriptwriting", script_res.provider_name, script_res.model_name)
                                self._checkpoints.save(
                                    generation_id=storyboard_id,
                                    stage="narration",
                                    chapter_id=planned.chapter_id,
                                    scene_id=scene_id,
                                    context_fingerprint=context.context_fingerprint,
                                    prompt_version=PROMPT_VERSION,
                                    provider_name=script_res.provider_name,
                                    model_name=script_res.model_name,
                                    payload=script_res.data,
                                )

                        if llm_calls_used >= self._settings.max_llm_calls_per_generation:
                            partial = True
                            limitations.append(
                                f"Stopped visual direction at MAX_LLM_CALLS_PER_GENERATION="
                                f"{self._settings.max_llm_calls_per_generation}."
                            )
                            break

                        # Stage B: Visual Direction (separate task so it can route to Groq)
                        visual_payload = {
                            "repository": context.payload["repository"],
                            "description": context.payload["description"],
                            "scene_id": scene_id,
                            "chapter_id": planned.chapter_id,
                            "chapter_title": planned.title,
                            "template": tmpl.value,
                            "evidence_ids": planned.required_evidence_ids or context.payload["evidence_ids"][:6],
                            "core_technologies": context.payload["core_technologies"][:8],
                            "components": context.payload["components"][:6],
                            "source_files": context.payload["source_files"][:3],
                            "architecture_version_status": context.payload["architecture_version_status"],
                            "narration_segments": [s.model_dump() for s in narration_segments],
                        }
                        scene_res = await call_stage(
                            TaskType.VISUAL_DIRECTION,
                            planned.chapter_id,
                            vd_prompt,
                            visual_payload,
                            VideoScene,
                        )
                        scene = scene_res.data
                        # Keep grounded narration from scriptwriting stage when produced separately
                        if narration_segments and not scene.narration:
                            scene = scene.model_copy(update={"narration": narration_segments})
                        record_provider_used("visual_direction", scene_res.provider_name, scene_res.model_name)
                        self._checkpoints.save(
                            generation_id=storyboard_id,
                            stage="scene",
                            chapter_id=planned.chapter_id,
                            scene_id=scene_id,
                            context_fingerprint=context.context_fingerprint,
                            prompt_version=PROMPT_VERSION,
                            provider_name=scene_res.provider_name,
                            model_name=scene_res.model_name,
                            payload=scene,
                        )

                    scenes.append(scene)
                    for ref in scene.evidence_references:
                        evidence_ids_used.add(ref.evidence_id)
                    for seg in scene.narration:
                        evidence_ids_used.update(seg.evidence_ids)
                    for asset in scene.asset_requests:
                        if asset.status == AssetStatus.UNRESOLVED:
                            unresolved_assets.append(asset)

                video_chapters.append(
                    VideoChapter(
                        chapter_id=planned.chapter_id,
                        order=planned.order,
                        title=planned.title,
                        learning_objective=planned.learning_objective,
                        explanation_scope=planned.explanation_scope,
                        component_ids=planned.component_ids,
                        required_evidence_ids=planned.required_evidence_ids,
                        suggested_templates=templates,
                        scenes=scenes,
                    )
                )

            title = (
                f"{profile.identity.full_name} — {request.component_id} Deep Dive"
                if request.mode == GenerationMode.COMPONENT_DEEP_DIVE
                else f"{profile.identity.full_name} — Repository Overview"
            )
            storyboard = VideoStoryboard(
                storyboard_id=storyboard_id,
                identity=profile.identity,
                commit_sha=profile.commit_sha,
                mode=request.mode.value,
                selected_component_id=request.component_id,
                repository_category=context.classification.category.value,
                title=title,
                summary=profile.description or f"Evidence-grounded walkthrough of {profile.identity.full_name}.",
                provider_name=provider_label,
                model_name=model_label,
                is_mock=is_mock,
                prompt_version=PROMPT_VERSION,
                architecture_artifact_id=architecture.artifact_id if architecture else None,
                architecture_version_status=(
                    architecture.version_status.value if architecture else "unknown"
                ),
                chapters=video_chapters,
                unresolved_questions=context.unresolved_questions,
                unresolved_assets=unresolved_assets,
                limitations=list(dict.fromkeys(limitations)),
                evidence_ids_used=sorted(evidence_ids_used),
                total_duration_seconds=None,
            )

            validation = validate_storyboard(storyboard, context.evidence_registry, kg)
            # Milestone 8.1 production integration: run educational quality evaluator (not just schema check!)
            known_eids = {r.evidence_id for r in context.evidence_registry.records}
            quality_report = evaluate_storyboard_quality(
                storyboard,
                known_evidence_ids=known_eids,
                has_source_excerpts=bool(context.source_files),
            )
            if not quality_report.educationally_strong:
                limitations.append(
                    f"Quality evaluator flagged educational depth/grounding improvements "
                    f"(avg_words_per_chapter={quality_report.avg_words_per_chapter}, "
                    f"warnings={quality_report.warning_count}, "
                    f"chapters_needing_revision={quality_report.chapters_needing_revision})."
                )
            if not validation.is_valid:
                status = GenerationStatus.VALIDATION_FAILED
            elif partial:
                status = GenerationStatus.PARTIAL
            else:
                status = GenerationStatus.COMPLETE

            usage_summary = usage_tracker.summarize()
            self._database.save_llm_usage_records(
                [r.model_dump() for r in usage_tracker.records]
            )

            record = GenerationRecord(
                storyboard_id=storyboard_id,
                identity=profile.identity,
                commit_sha=profile.commit_sha,
                mode=request.mode,
                selected_component_id=request.component_id,
                status=status,
                provider_name=provider_label,
                model_name=model_label,
                is_mock=is_mock,
                prompt_version=PROMPT_VERSION,
                context_fingerprint=context.context_fingerprint,
                architecture_artifact_id=architecture.artifact_id if architecture else None,
                architecture_fingerprint=context.architecture_fingerprint,
                repository_classification=context.classification,
                chapter_plan=chapter_plan,
                evidence_registry=context.evidence_registry,
                storyboard=storyboard,
                validation_report=validation,
                llm_calls_used=llm_calls_used,
                source_files_fetched=len(context.source_files),
                bytes_fetched=context.bytes_fetched,
                limitations=list(dict.fromkeys(limitations)),
                provider_availability=provider_availability,
                task_routing=task_routing,
                providers_used=providers_used,
                token_usage=usage_summary,
                fallback_history=fallback_history,
                resumed_from_checkpoint=resumed_any,
            )
            self._database.save_generation_record(record)
            return record

        except LLMProviderError as exc:
            usage_summary = usage_tracker.summarize()
            self._database.save_llm_usage_records(
                [r.model_dump() for r in usage_tracker.records]
            )
            partial_status = GenerationStatus.PARTIAL if (chapter_plan or video_chapters) else GenerationStatus.FAILED
            record = GenerationRecord(
                storyboard_id=storyboard_id,
                identity=profile.identity,
                commit_sha=profile.commit_sha,
                mode=request.mode,
                selected_component_id=request.component_id,
                status=partial_status,
                provider_name=provider_label,
                model_name=model_label,
                is_mock=is_mock,
                prompt_version=PROMPT_VERSION,
                context_fingerprint=context.context_fingerprint,
                architecture_artifact_id=architecture.artifact_id if architecture else None,
                architecture_fingerprint=context.architecture_fingerprint,
                repository_classification=context.classification,
                chapter_plan=chapter_plan,
                evidence_registry=context.evidence_registry,
                llm_calls_used=llm_calls_used,
                source_files_fetched=len(context.source_files),
                bytes_fetched=context.bytes_fetched,
                limitations=list(dict.fromkeys(limitations)),
                error_message=redact_secrets(str(exc)),
                provider_availability=provider_availability,
                task_routing=task_routing,
                providers_used=providers_used,
                token_usage=usage_summary,
                fallback_history=fallback_history,
                resumed_from_checkpoint=resumed_any,
            )
            self._database.save_generation_record(record)
            raise

    async def resume(self, storyboard_id: str) -> GenerationRecord:
        """Resume an interrupted or partial storyboard generation from its latest checkpoints."""
        existing = self._database.get_generation_record(storyboard_id)
        if existing is None:
            raise LookupError(f"Storyboard '{storyboard_id}' not found.")
        req = GenerationRequest(
            mode=existing.mode,
            component_id=existing.selected_component_id,
            force_refresh=False,
        )
        return await self.generate(
            existing.identity.owner,
            existing.identity.repo,
            req,
            resume=True,
        )

    def list_storyboards(self, owner: str, repo: str) -> list[GenerationSummary]:
        return self._database.list_generation_summaries(owner, repo)

    def get_storyboard(self, storyboard_id: str) -> GenerationRecord | None:
        return self._database.get_generation_record(storyboard_id)


def _make_storyboard_id(
    *,
    owner: str,
    repo: str,
    commit_sha: str,
    mode: GenerationMode,
    component_id: str | None,
    provider_name: str,
    model_name: str,
    prompt_version: str,
    context_fingerprint: str,
) -> str:
    raw = "|".join(
        [
            owner.lower(),
            repo.lower(),
            commit_sha,
            mode.value,
            component_id or "",
            provider_name,
            model_name,
            prompt_version,
            context_fingerprint,
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:14]
    mode_slug = "comp" if mode == GenerationMode.COMPONENT_DEEP_DIVE else "overview"
    return f"sb:{owner.lower()}_{repo.lower()}:{mode_slug}:{digest}"
