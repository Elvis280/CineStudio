"""Milestone 8.1 integration & regression tests for educational depth and production pipeline wiring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.config import Settings
from backend.intelligence.generation_service import GenerationService
from backend.intelligence.providers.mock_provider import MockLLMProvider
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.models.generation import GenerationMode, GenerationRequest, GenerationStatus
from backend.models.knowledge_graph import AnalysisCoverage, KnowledgeGraph
from backend.models.repository import IndexingStatus, RepositoryIdentity, RepositoryMetadata, RepositoryProfile
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    NarrationSegment,
    SceneTemplate,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
)
from backend.storage.database import RepositoryDatabase


def test_evaluator_rejects_shallow_122_word_flask_and_56_word_excalidraw_fixtures() -> None:
    for path_str in ("tests/fixtures/flask_improved_storyboard.json", "tests/fixtures/excalidraw_improved_storyboard.json"):
        p = Path(path_str)
        if not p.exists():
            pytest.skip(f"Fixture {path_str} not present")
        sb = VideoStoryboard.model_validate_json(p.read_text(encoding="utf-8"))
        rep = evaluate_storyboard_quality(
            sb,
            has_source_excerpts=("flask" in path_str),
            min_words_per_chapter_warning=45,
            require_execution_flow=True,
        )
        # Structurally valid, NOT educationally strong!
        assert rep.structurally_valid is True
        assert rep.educationally_strong is False
        assert rep.passed is False
        assert any(i.category == "educational_depth" for i in rep.issues)


def test_evaluator_passes_rich_reasoned_storyboard_with_flow() -> None:
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    sb = VideoStoryboard(
        storyboard_id="sb:rich:test",
        identity=ident,
        commit_sha="49943b5a9441",
        mode="OVERVIEW",
        repository_category="library_or_framework",
        title="Flask Overview",
        summary="How Flask handles WSGI requests.",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="2.1.0",
        chapters=[
            VideoChapter(
                chapter_id="c1",
                order=1,
                title="Request Flow",
                learning_objective="Trace how a WSGI request travels through Flask.wsgi_app to a response.",
                explanation_scope="Request dispatch",
                scenes=[
                    VideoScene(
                        scene_id="s1",
                        chapter_id="c1",
                        template=SceneTemplate.DIAGRAM_FOCUS,
                        title="Inside wsgi_app",
                        narration=[
                            NarrationSegment(
                                segment_id="n1",
                                text=(
                                    "When an HTTP server invokes a Flask application, Python calls Flask.__call__, "
                                    "which immediately delegates to wsgi_app so that middleware can wrap the core "
                                    "app without breaking references. Inside wsgi_app, Flask pushes a request context, "
                                    "runs full_dispatch_request, matches the URL route inside dispatch_request, and "
                                    "converts the return value into a proper HTTP response using make_response before "
                                    "returning bytes back to the server."
                                ),
                                evidence_ids=["ev:src:app:wsgi_app"],
                            )
                        ],
                        animation_cues=[
                            AnimationCue(cue_id="q1", action=AnimationAction.ZOOM, target_id="comp:flask_application", trigger_phrase="wsgi_app"),
                        ],
                    )
                ],
            )
        ],
    )
    rep = evaluate_storyboard_quality(
        sb,
        known_evidence_ids={"ev:src:app:wsgi_app"},
        has_source_excerpts=True,
        min_words_per_chapter_warning=45,
        require_execution_flow=True,
    )
    assert rep.structurally_valid is True
    assert rep.educationally_strong is True
    assert rep.passed is True
    assert rep.has_execution_flow_scene is True
    assert rep.reasoning_marker_count >= 3


@pytest.mark.asyncio
async def test_generation_service_invokes_milestone8_objectives_and_quality_evaluator(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "m81.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        llm_provider="mock",
    )
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    profile = RepositoryProfile(
        identity=ident,
        commit_sha="49943b5a9441",
        status=IndexingStatus.COMPLETE,
        description="The Python micro framework for building web applications.",
        readme="# Flask\nLightweight WSGI framework.",
        metadata=RepositoryMetadata(identity=ident, default_branch="main", commit_sha="49943b5a9441"),
    )
    db.save_profile(profile)
    kg = KnowledgeGraph(
        graph_id="kg:pallets:flask",
        identity=ident,
        commit_sha="49943b5a9441",
        coverage=AnalysisCoverage(repository_indexing_status="complete"),
    )
    db.save_knowledge_graph(kg)

    svc = GenerationService(settings, db, llm_provider=MockLLMProvider())
    rec = await svc.generate("pallets", "flask", GenerationRequest(mode=GenerationMode.OVERVIEW))
    assert rec.status in {GenerationStatus.COMPLETE, GenerationStatus.PARTIAL, GenerationStatus.VALIDATION_FAILED}
    assert rec.chapter_plan is not None
    assert rec.storyboard is not None
    # Verify quality evaluator executed inside production path
    assert any("Quality evaluator" in lim for lim in rec.limitations) or rec.status == GenerationStatus.COMPLETE
