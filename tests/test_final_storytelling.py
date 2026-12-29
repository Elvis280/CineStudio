"""Regression tests for Final Storytelling Refinement before Milestone 9."""

from __future__ import annotations

import json

from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.intelligence.usage_tracker import UsageTracker
from backend.models.repository import RepositoryIdentity
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    NarrationSegment,
    SceneTemplate,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
)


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
    tracker = UsageTracker(generation_id="sb:ser:test", max_total_tokens=10000, provider_budgets={})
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
