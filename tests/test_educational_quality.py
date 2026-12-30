"""Narration and storytelling educational quality regression tests."""

from __future__ import annotations
import json
from pathlib import Path
import pytest
from backend.config import Settings
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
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
from backend.intelligence.usage_tracker import UsageTracker
from backend.models.repository import RepositoryIdentity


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


def test_evaluator_flags_unverified_gitdiagram_claimed_as_verified() -> None:
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    sb = VideoStoryboard(
        storyboard_id="sb:fact:test",
        identity=ident,
        commit_sha="49943b5a9441",
        mode="OVERVIEW",
        repository_category="library_or_framework",
        title="Test",
        summary="Test",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="3.0.0",
        architecture_version_status="unknown",
        chapters=[
            VideoChapter(
                chapter_id="c1",
                order=1,
                title="Arch",
                learning_objective="Explore how components interact.",
                explanation_scope="Architecture",
                scenes=[
                    VideoScene(
                        scene_id="s1",
                        chapter_id="c1",
                        template=SceneTemplate.DIAGRAM_OVERVIEW,
                        title="Architecture",
                        narration=[
                            NarrationSegment(
                                segment_id="n1",
                                text="According to our component analysis, Flask has twenty-two verified connections handling routing and responses because it delegates cleanly.",
                                evidence_ids=["ev:arch:gitdiagram"],
                            )
                        ],
                        animation_cues=[AnimationCue(cue_id="q1", action=AnimationAction.ENTER, target_id="mascot", scene_event="scene_start")],
                    )
                ],
            )
        ],
    )
    rep = evaluate_storyboard_quality(sb, known_evidence_ids={"ev:arch:gitdiagram"}, has_source_excerpts=True)
    assert rep.structurally_valid is False
    assert any(i.severity == "critical" and i.category == "factual_accuracy" for i in rep.issues)
    assert any(i.severity == "info" and i.category == "spoken_style" for i in rep.issues)


def test_usage_tracker_records_json_serialize_cleanly() -> None:
    tracker = UsageTracker(generation_id="sb:ser:test", max_total_tokens=10000)
    tracker.reconcile_and_record(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        task_type="scriptwriting",
        chapter_id=None,
        estimated_tokens=100,
        raw_usage={"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
        reasoning_included_in_total=True,
        latency_ms=420,
        retry_count=0,
        status="success",
    )
    payload = {
        "summary": tracker.summarize().model_dump(mode="json"),
        "records": [r.model_dump(mode="json") for r in tracker.records],
    }
    encoded = json.dumps(payload)
    assert "gemini-3.5-flash-lite" in encoded
    assert "200" in encoded
