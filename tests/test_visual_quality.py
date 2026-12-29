"""Regression tests for Visual Quality Correction (placeholders, workflows, beats, gestures)."""

from backend.intelligence.visual_validator import validate_timeline_visuals
from backend.models.storyboard import VisualBeat


def test_problem_solution_placeholders_blocked():
    timeline = {
        "scenes": [
            {
                "scene_id": "ch1_s1",
                "template": "problem_solution",
                "duration_seconds": 30.0,
                "problem_text": "Problem",
                "solution_text": "Solution",
                "visual_beats": [],
            }
        ]
    }
    report = validate_timeline_visuals(timeline)
    assert not report.passed
    assert report.critical_count >= 1
    assert any(i.category == "placeholder_content" for i in report.issues)


def test_user_flow_missing_steps_blocked():
    timeline = {
        "scenes": [
            {
                "scene_id": "ch2_s1",
                "template": "user_flow",
                "duration_seconds": 25.0,
                "flow_steps": [],
                "visual_beats": [],
            }
        ]
    }
    report = validate_timeline_visuals(timeline)
    assert not report.passed
    assert any(i.category == "missing_workflow" for i in report.issues)


def test_rich_project_specific_timeline_passes_with_zero_criticals():
    timeline = {
        "scenes": [
            {
                "scene_id": "ch1_s1",
                "template": "mascot_intro",
                "duration_seconds": 32.0,
                "character": {"gesture": "present"},
                "visual_beats": [
                    {"beat_id": "b1", "title": "Core Idea", "detail": "Scalar DAG"},
                    {"beat_id": "b2", "title": "Backprop", "detail": "Reverse-mode autodiff"},
                ],
            },
            {
                "scene_id": "ch2_s1",
                "template": "problem_solution",
                "duration_seconds": 34.0,
                "character": {"gesture": "compare"},
                "problem_text": "Large ML frameworks hide gradient math behind C++ and CUDA.",
                "solution_text": "Micrograd tracks scalar operations in ~150 lines of Python.",
                "visual_beats": [
                    {"beat_id": "b1", "title": "Problem", "detail": "Opaque layers"},
                    {"beat_id": "b2", "title": "Solution", "detail": "Transparent Value nodes"},
                ],
            },
            {
                "scene_id": "ch3_s1",
                "template": "user_flow",
                "duration_seconds": 40.0,
                "character": {"gesture": "pointRight"},
                "flow_steps": [
                    {"label": "Scalar Value", "doodle": "code", "description": "Wrap float data"},
                    {"label": "Forward Pass", "doodle": "process", "description": "Build DAG ops"},
                    {"label": "Backward Pass", "doodle": "network", "description": "Chain rule grads"},
                ],
                "visual_beats": [
                    {"beat_id": "b1", "title": "Wrap", "target_step_index": 0},
                    {"beat_id": "b2", "title": "Compute", "target_step_index": 1},
                    {"beat_id": "b3", "title": "Differentiate", "target_step_index": 2},
                ],
            },
        ]
    }
    report = validate_timeline_visuals(timeline)
    assert report.passed
    assert report.critical_count == 0
    assert report.total_visual_beats == 7
    assert len(report.distinct_gestures) == 3


def test_gesture_monotony_and_low_beats_emit_warnings():
    timeline = {
        "scenes": [
            {"scene_id": f"s{i}", "template": "mascot_intro", "duration_seconds": 28.0, "character": {"gesture": "explain"}, "visual_beats": []}
            for i in range(4)
        ]
    }
    report = validate_timeline_visuals(timeline)
    assert report.passed  # stylistic warnings do not hard-block
    cats = {i.category for i in report.issues}
    assert "visual_beat_coverage" in cats
    assert "character_monotony" in cats


def test_visual_beat_model_validation():
    vb = VisualBeat(
        beat_id="ch4_b1",
        trigger_phrase="backward pass",
        action="highlight",
        title="Gradient Flow",
        detail="Traverse DAG in reverse topological order",
        equation="self.grad += out.grad",
        target_step_index=2,
        character_gesture="pointRight",
    )
    assert vb.equation == "self.grad += out.grad"
    assert vb.character_gesture == "pointRight"
