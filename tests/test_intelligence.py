"""Unit tests for repository classification, context building, LLM adapter, and validation."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from backend.config import Settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.intelligence.context_builder import ContextBuilder
from backend.intelligence.provider import LLMOutputValidationError, LLMProviderError
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider
from backend.intelligence.repository_classifier import classify_repository
from backend.intelligence.source_retriever import SourceRetriever
from backend.intelligence.storyboard_validator import validate_storyboard
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureComponent,
    ArchitectureProviderStatus,
    SourceReference,
    VersionVerificationStatus,
)
from backend.models.evidence import EvidenceKind, EvidenceRecord, EvidenceRegistry
from backend.models.generation import GenerationMode, RepositoryCategory
from backend.models.repository import (
    EvidenceClassification,
    RepositoryFile,
    RepositoryIdentity,
    RepositoryMetadata,
    RepositoryProfile,
    Technology,
    TechnologyContext,
)
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    AssetReference,
    AssetStatus,
    ChapterPlan,
    NarrationSegment,
    SceneTemplate,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
    VisualElement,
)


def _settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        github_token="gh-secret-never-send-to-llm",
        database_path=tmp_path / "m3.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        llm_provider="openai_compatible",
        llm_base_url="http://localhost:11434/v1",
        llm_api_key="local-llm-key",
        llm_model="test-model",
        llm_max_retries=1,
        max_source_files_per_generation=2,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _flask_like_profile() -> RepositoryProfile:
    identity = RepositoryIdentity(
        owner="pallets",
        repo="flask",
        canonical_url="https://github.com/pallets/flask",
    )
    return RepositoryProfile(
        identity=identity,
        commit_sha="sha-flask-1",
        description="The Python micro framework for building web applications.",
        readme="# Flask\nLightweight WSGI web application framework.",
        readme_path="README.md",
        metadata=RepositoryMetadata(
            identity=identity,
            description="The Python micro framework for building web applications.",
            default_branch="main",
            commit_sha="sha-flask-1",
            homepage_url="https://flask.palletsprojects.com",
            primary_language="Python",
        ),
        deployment_urls=["https://flask.palletsprojects.com"],
        files=[
            RepositoryFile(path="pyproject.toml", size=100, sha="m1", is_manifest=True),
            RepositoryFile(path="src/flask/app.py", size=200, sha="f1", is_entrypoint=True),
            RepositoryFile(path="src/flask/ctx.py", size=180, sha="f2"),
            RepositoryFile(path="src/flask/blueprints.py", size=160, sha="f3"),
        ],
        technologies=[
            Technology(
                name="Flask",
                category="framework",
                version=">=3.0",
                source_file="pyproject.toml",
                evidence="core dep",
                confidence=0.98,
                evidence_classification=EvidenceClassification.CONFIRMED_USAGE,
                context=TechnologyContext.CORE_RUNTIME,
            ),
            Technology(
                name="Celery",
                category="infrastructure",
                version="5.2.7",
                source_file="examples/celery/requirements.txt",
                evidence="example dep",
                confidence=0.85,
                evidence_classification=EvidenceClassification.DECLARED_DEPENDENCY,
                context=TechnologyContext.EXAMPLE_OR_DEMO,
            ),
        ],
    )


def test_repository_classifier_treats_flask_as_library_not_deployed_app() -> None:
    profile = _flask_like_profile()
    cls = classify_repository(profile)
    assert cls.category == RepositoryCategory.LIBRARY_OR_FRAMEWORK
    assert cls.has_deployed_app_evidence is False

    # Web application with deployed URL
    web_id = RepositoryIdentity(owner="acme", repo="shop", canonical_url="https://github.com/acme/shop")
    web = RepositoryProfile(
        identity=web_id,
        commit_sha="sha-web",
        description="A modern web application dashboard.",
        metadata=RepositoryMetadata(identity=web_id, default_branch="main", commit_sha="sha-web"),
        deployment_urls=["https://shop.example.com"],
        technologies=[
            Technology(
                name="Next.js",
                category="framework",
                source_file="package.json",
                evidence="dep",
                confidence=0.9,
                context=TechnologyContext.CORE_RUNTIME,
            )
        ],
    )
    web_cls = classify_repository(web)
    assert web_cls.category == RepositoryCategory.WEB_APPLICATION
    assert web_cls.has_deployed_app_evidence is True

    # ML project
    ml_id = RepositoryIdentity(owner="acme", repo="model", canonical_url="https://github.com/acme/model")
    ml = RepositoryProfile(
        identity=ml_id,
        commit_sha="sha-ml",
        description="Neural network training repo.",
        metadata=RepositoryMetadata(identity=ml_id, default_branch="main", commit_sha="sha-ml"),
        technologies=[
            Technology(
                name="PyTorch",
                category="ml_framework",
                source_file="requirements.txt",
                evidence="dep",
                confidence=0.9,
                context=TechnologyContext.CORE_RUNTIME,
            )
        ],
    )
    assert classify_repository(ml).category == RepositoryCategory.MACHINE_LEARNING_PROJECT


@pytest.mark.asyncio
async def test_bounded_context_filters_examples_and_pins_source_retrieval(tmp_path: Path) -> None:
    requested_refs: list[str | None] = []
    app_b64 = base64.b64encode(b"class Flask:\n    pass\n").decode("ascii")

    def gh_handler(request: httpx.Request) -> httpx.Response:
        requested_refs.append(request.url.params.get("ref"))
        return httpx.Response(200, json={"encoding": "base64", "content": app_b64, "size": 24})

    settings = _settings(tmp_path, max_source_files_per_generation=1)
    profile = _flask_like_profile()
    kg = KnowledgeGraphBuilder(settings).build(profile, architecture=None)
    retriever = SourceRetriever(settings, github_transport=httpx.MockTransport(gh_handler))
    ctx = await ContextBuilder(settings, retriever).build(
        profile, kg, None, mode=GenerationMode.OVERVIEW, fetch_source=True
    )

    core_names = {t["name"] for t in ctx.payload["core_technologies"]}
    assert "Flask" in core_names
    assert "Celery" not in core_names
    assert len(ctx.source_files) == 1
    assert all(ref == "sha-flask-1" for ref in requested_refs)
    assert ctx.payload["architecture_available"] is False


@pytest.mark.asyncio
async def test_openai_compatible_provider_retries_invalid_json_and_isolates_tokens(tmp_path: Path) -> None:
    attempts = {"count": 0}

    def llm_handler(request: httpx.Request) -> httpx.Response:
        # Must NEVER send GITHUB_TOKEN
        auth = request.headers.get("Authorization", "")
        assert "gh-secret-never-send-to-llm" not in auth
        assert auth == "Bearer local-llm-key"
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "not valid json"}}]},
            )
        valid = ChapterPlan(
            mode="OVERVIEW",
            repository_category="library_or_framework",
            rationale="Grounded plan.",
            chapters=[],
        ).model_dump_json()
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": valid}}]},
        )

    provider = OpenAICompatibleProvider(_settings(tmp_path), transport=httpx.MockTransport(llm_handler))
    plan = await provider.generate_structured(
        task_name="plan_chapters",
        system_prompt="test",
        user_payload={"k": "v"},
        response_model=ChapterPlan,
    )
    assert attempts["count"] == 2
    assert plan.rationale == "Grounded plan."

    # Always-failing invalid JSON raises LLMOutputValidationError
    def bad_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    bad_provider = OpenAICompatibleProvider(_settings(tmp_path, llm_max_retries=1), transport=httpx.MockTransport(bad_json))
    with pytest.raises(LLMOutputValidationError):
        await bad_provider.generate_structured(
            task_name="plan_chapters",
            system_prompt="test",
            user_payload={},
            response_model=ChapterPlan,
        )

    # HTTP 500 raises LLMProviderError (no silent mock fallback)
    def server_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    fail_provider = OpenAICompatibleProvider(_settings(tmp_path), transport=httpx.MockTransport(server_fail))
    with pytest.raises(LLMProviderError):
        await fail_provider.generate_structured(
            task_name="plan_chapters",
            system_prompt="test",
            user_payload={},
            response_model=ChapterPlan,
        )


def test_storyboard_validator_catches_bad_refs_triggers_and_executable_markup(tmp_path: Path) -> None:
    profile = _flask_like_profile()
    arch = ArchitectureArtifact(
        artifact_id="arch:1",
        identity=profile.identity,
        requested_commit_sha=profile.commit_sha,
        provider_name="gitdiagram_mcp",
        provider_status=ArchitectureProviderStatus.AVAILABLE,
        version_status=VersionVerificationStatus.UNKNOWN,
        components=[
            ArchitectureComponent(
                id="comp:app",
                name="App",
                source_references=[SourceReference(path="src/flask/app.py", validated=True)],
            )
        ],
    )
    kg = KnowledgeGraphBuilder(_settings(tmp_path)).build(profile, arch)
    registry = EvidenceRegistry(
        identity=profile.identity,
        commit_sha=profile.commit_sha,
        records=[
            EvidenceRecord(
                evidence_id="ev:valid:1",
                identity=profile.identity,
                commit_sha=profile.commit_sha,
                classification=EvidenceKind.DIRECTLY_OBSERVED_SOURCE,
                provider_provenance="github_api",
                summary="Valid evidence",
            )
        ],
    )

    bad_sb = VideoStoryboard(
        storyboard_id="sb:bad",
        identity=profile.identity,
        commit_sha=profile.commit_sha,
        mode="OVERVIEW",
        repository_category="library_or_framework",
        title="Bad",
        summary="Bad",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="1.0.0",
        chapters=[
            VideoChapter(
                chapter_id="ch_1",
                order=1,
                title="Test",
                learning_objective="Test",
                explanation_scope="Test",
                scenes=[
                    VideoScene(
                        scene_id="s_1",
                        chapter_id="ch_1",
                        template=SceneTemplate.APP_SCREENSHOT,
                        title="Bad Scene",
                        narration=[
                            NarrationSegment(
                                segment_id="seg_1",
                                text="Flask runs Flask once <script>alert(1)</script>.",
                                evidence_ids=["ev:nonexistent"],
                            )
                        ],
                        component_ids=["comp:missing"],
                        visual_elements=[
                            VisualElement(element_id="el_1", element_type="title", content="Title")
                        ],
                        animation_cues=[
                            AnimationCue(
                                cue_id="c_1",
                                action=AnimationAction.HIGHLIGHT,
                                target_id="el_missing",
                                trigger_phrase="Flask",
                                occurrence_index=5,
                            ),
                            AnimationCue(
                                cue_id="c_2",
                                action=AnimationAction.REVEAL,
                                target_id="el_1",
                                trigger_phrase="missing phrase",
                                occurrence_index=0,
                            ),
                        ],
                        asset_requests=[],
                    )
                ],
            )
        ],
    )

    report = validate_storyboard(bad_sb, registry, kg)
    assert report.is_valid is False
    codes = {i.code for i in report.issues}
    assert "EXECUTABLE_CONTENT_DETECTED" in codes
    assert "INVALID_NARRATION_EVIDENCE_ID" in codes
    assert "INVALID_COMPONENT_ID" in codes
    assert "INVALID_ANIMATION_TARGET" in codes
    assert "INVALID_OCCURRENCE_INDEX" in codes
    assert "TRIGGER_PHRASE_NOT_FOUND" in codes
    assert "MISSING_SCREENSHOT_ASSET_REQUEST" in codes

    # Valid screenshot scene explicitly marked UNRESOLVED passes
    good_sb = VideoStoryboard(
        storyboard_id="sb:good",
        identity=profile.identity,
        commit_sha=profile.commit_sha,
        mode="OVERVIEW",
        repository_category="web_application",
        title="Good",
        summary="Good",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="1.0.0",
        chapters=[
            VideoChapter(
                chapter_id="ch_1",
                order=1,
                title="Preview",
                learning_objective="Preview",
                explanation_scope="Preview",
                scenes=[
                    VideoScene(
                        scene_id="s_1",
                        chapter_id="ch_1",
                        template=SceneTemplate.APP_SCREENSHOT,
                        title="Preview",
                        narration=[
                            NarrationSegment(
                                segment_id="seg_1",
                                text="Flask runs Flask here.",
                                evidence_ids=["ev:valid:1"],
                            )
                        ],
                        asset_requests=[
                            AssetReference(
                                asset_id="asset:shot",
                                asset_type="screenshot",
                                status=AssetStatus.UNRESOLVED,
                                description="Pending capture",
                            )
                        ],
                        animation_cues=[
                            AnimationCue(
                                cue_id="c_1",
                                action=AnimationAction.REVEAL,
                                target_id="asset:shot",
                                trigger_phrase="Flask",
                                occurrence_index=1,
                            )
                        ],
                    )
                ],
            )
        ],
    )
    good_report = validate_storyboard(good_sb, registry, kg)
    assert good_report.is_valid is True
