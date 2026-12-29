"""Automated unit tests for Milestone 8: Intelligent Storytelling, Evidence Retrieval & Educational Quality."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.capture.capture_service import ScreenshotCaptureService
from backend.config import Settings
from backend.intelligence.graph_enrichment import enrich_graph_with_screenshot, enrich_graph_with_source_excerpt
from backend.intelligence.learning_objectives import plan_educational_objectives, select_adaptive_chapters
from backend.intelligence.quality_evaluator import evaluate_storyboard_quality
from backend.intelligence.source_excerpts import (
    build_source_excerpt,
    extract_python_symbols,
    is_binary_or_generated,
    redact_secrets,
    verify_excerpt_matches_source,
)
from backend.models.application import (
    CaptureRequest,
    CaptureStatus,
    ScreenshotArtifact,
    ScreenshotRegion,
)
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


def test_source_excerpt_ast_redaction_and_verification() -> None:
    sample = (
        'API_KEY = "sk-supersecretvalue1234567890"\n'
        "class FlaskApp:\n"
        '    """Lightweight WSGI app."""\n'
        "    def full_dispatch_request(self):\n"
        "        return 'ok'\n\n"
        "@app.route('/hello')\n"
        "def hello():\n"
        "    return 'hi'\n"
    )
    cleaned, count = redact_secrets(sample)
    assert count >= 1
    assert "sk-supersecretvalue" not in cleaned
    assert is_binary_or_generated("dist/bundle.min.js", b"abc") is True
    assert is_binary_or_generated("src/app.py", b"\x00\x01binary") is True
    assert is_binary_or_generated("src/app.py", b"def ok(): pass") is False

    syms = extract_python_symbols(cleaned)
    names = {s.name for s in syms}
    assert {"FlaskApp", "full_dispatch_request", "hello"}.issubset(names)
    hello = next(s for s in syms if s.name == "hello")
    assert hello.kind == "route"

    ex = build_source_excerpt(
        repository_id="pallets/flask",
        commit_sha="49943b5a9441",
        file_path="src/flask/app.py",
        full_source=sample,
        preferred_symbols=["FlaskApp"],
        max_lines=10,
    )
    assert ex.start_line == 2
    assert "FlaskApp" in ex.symbols
    assert verify_excerpt_matches_source(ex, sample) is True


def test_adaptive_objectives_and_chapters_differ_by_repo_type() -> None:
    flask_objs = plan_educational_objectives(
        repo_name="pallets/flask",
        category="library_or_framework",
        has_architecture=True,
        has_source_excerpts=True,
        has_usable_screenshots=False,
    )
    flask_chs = select_adaptive_chapters(
        category="library_or_framework",
        has_architecture=True,
        has_source_excerpts=True,
        has_usable_screenshots=False,
    )
    flask_tpls = [c["template"] for c in flask_chs]
    assert "app_screenshot" not in flask_tpls
    assert "code_walkthrough" in flask_tpls
    assert "diagram_focus" in flask_tpls
    assert any(o.category == "source_code" for o in flask_objs)

    exc_chs = select_adaptive_chapters(
        category="web_application",
        has_architecture=True,
        has_source_excerpts=False,
        has_usable_screenshots=True,
    )
    exc_tpls = [c["template"] for c in exc_chs]
    assert "app_screenshot" in exc_tpls
    assert "code_walkthrough" not in exc_tpls
    assert flask_tpls != exc_tpls


def test_quality_evaluator_flags_critical_and_revision_chapters() -> None:
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    sb = VideoStoryboard(
        storyboard_id="sb:qtest",
        identity=ident,
        commit_sha="abc",
        mode="OVERVIEW",
        repository_category="library_or_framework",
        title="Test",
        summary="Test",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="2.0.0",
        chapters=[
            VideoChapter(
                chapter_id="c1",
                order=1,
                title="Ch1",
                learning_objective="Explain why Flask exists.",
                explanation_scope="overview",
                scenes=[
                    VideoScene(
                        scene_id="s1",
                        chapter_id="c1",
                        template=SceneTemplate.CODE_WALKTHROUGH,
                        title="Code",
                        narration=[
                            NarrationSegment(
                                segment_id="n1",
                                text="This revolutionary class handles everything cleanly in the core runtime.",
                                evidence_ids=["ev:missing:123"],
                            )
                        ],
                        animation_cues=[AnimationCue(cue_id="q1", action=AnimationAction.REVEAL, target_id="code", scene_event="scene_start")],
                    )
                ],
            )
        ],
    )
    rep = evaluate_storyboard_quality(sb, known_evidence_ids={"ev:doc:1"}, has_source_excerpts=False)
    assert rep.passed is False
    assert rep.critical_count >= 2
    assert "c1" in rep.chapters_needing_revision
    assert any(i.category == "tone" for i in rep.issues)


def test_incremental_graph_enrichment_for_source_and_screenshot() -> None:
    ident = RepositoryIdentity(owner="demo", repo="app", canonical_url="https://github.com/demo/app")
    kg = KnowledgeGraph(
        graph_id="kg:demo:app",
        identity=ident,
        commit_sha="abc",
        coverage=AnalysisCoverage(repository_indexing_status="complete"),
    )
    ex = build_source_excerpt(
        repository_id="demo/app",
        commit_sha="abc",
        file_path="app.py",
        full_source="class App:\n    def run(self):\n        pass\n",
    )
    r1 = enrich_graph_with_source_excerpt(kg, ex)
    assert r1["added_nodes"] >= 3
    assert r1["added_edges"] >= 2

    art = ScreenshotArtifact(
        artifact_id="shot:1",
        identity=ident,
        commit_sha="abc",
        cache_key="k1",
        original_url="https://excalidraw.com/",
        page_title="Excalidraw",
        regions=[ScreenshotRegion(region_id="reg_0", kind="button", label="Share", x=10, y=10, width=80, height=32, norm_x=0.1, norm_y=0.1, norm_width=0.1, norm_height=0.05)],
    )
    r2 = enrich_graph_with_screenshot(kg, art)
    assert r2["added_nodes"] == 2
    assert r2["added_edges"] == 1


@pytest.mark.asyncio
async def test_fail_closed_arbitrary_screenshot_capture(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "test.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        screenshot_cache_dir=tmp_path / "shots",
        allow_arbitrary_public_capture=False,
        egress_proxy_verified=False,
    )
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    ident = RepositoryIdentity(owner="demo", repo="app", canonical_url="https://github.com/demo/app")
    profile = RepositoryProfile(
        identity=ident,
        commit_sha="abc",
        status=IndexingStatus.COMPLETE,
        metadata=RepositoryMetadata(identity=ident, default_branch="main", commit_sha="abc"),
    )
    svc = ScreenshotCaptureService(settings, db)
    res = await svc.capture_for_repository(profile, CaptureRequest(urls=["https://example.com"]))
    assert res.status == CaptureStatus.BLOCKED
    assert res.blocked_count == 1
    assert "fail-closed" in (res.artifacts[0].error_reason or "").lower()
