"""Regression tests for dynamic shot-based visual composition and graph validation."""

from backend.intelligence.shot_validator import (
    looks_like_director_instruction,
    validate_shot_plan,
)
from backend.models.shots import (
    AnimationActionType,
    AnimationEvent,
    ChapterShotPlan,
    GraphEdgeSpec,
    GraphNodeSpec,
    ShotCharacter,
    ShotLayout,
    VisualObject,
    VisualObjectType,
    VisualShot,
)


def _sample_branching_shot() -> VisualShot:
    return VisualShot(
        shot_id="s1_graph",
        title="Forward & Backward Pass",
        educational_purpose="Demonstrate scalar DAG evaluation and reverse-mode gradients.",
        provenance="illustrative_example",
        layout=ShotLayout.FULL_GRAPH,
        start_ratio=0.0,
        end_ratio=0.6,
        character=ShotCharacter(visible=False),
        nodes=[
            GraphNodeSpec(id="a", label="a", node_kind="input", value_text="data: 2.0", secondary_text="grad: 0.0", color_role="input"),
            GraphNodeSpec(id="b", label="b", node_kind="input", value_text="data: -3.0", secondary_text="grad: 0.0", color_role="input"),
            GraphNodeSpec(id="mul", label="*", node_kind="op", color_role="op"),
            GraphNodeSpec(id="c", label="c", node_kind="value", value_text="data: ?", secondary_text="grad: 0.0", color_role="output"),
        ],
        edges=[
            GraphEdgeSpec(id="e_a_mul", from_id="a", to_id="mul"),
            GraphEdgeSpec(id="e_b_mul", from_id="b", to_id="mul"),
            GraphEdgeSpec(id="e_mul_c", from_id="mul", to_id="c"),
        ],
        animations=[
            AnimationEvent(id="ev1", action=AnimationActionType.REVEAL, target_id="a", offset_ratio=0.05),
            AnimationEvent(id="ev2", action=AnimationActionType.REVEAL, target_id="b", offset_ratio=0.1),
            AnimationEvent(id="ev3", action=AnimationActionType.DRAW, target_id="e_a_mul", offset_ratio=0.2),
            AnimationEvent(id="ev4", action=AnimationActionType.TRACE_EDGE, target_id="e_mul_c", offset_ratio=0.45, pulse_label="-6.0"),
            AnimationEvent(id="ev5", action=AnimationActionType.UPDATE_VALUE, target_id="c", offset_ratio=0.55, new_value="data: -6.0", new_secondary_value="grad: 1.0"),
            AnimationEvent(id="ev6", action=AnimationActionType.REVERSE_TRACE, target_id="e_a_mul", offset_ratio=0.75, pulse_label="-3.0"),
            AnimationEvent(id="ev7", action=AnimationActionType.UPDATE_VALUE, target_id="a", offset_ratio=0.88, new_secondary_value="grad: -3.0"),
        ],
    )


def test_director_instruction_leak_detected_and_blocked():
    assert looks_like_director_instruction("Show a single neuron as a small node in a DAG")
    assert looks_like_director_instruction("Highlight backward arrows in the graph")
    assert not looks_like_director_instruction("Forward & Backward Pass")
    assert not looks_like_director_instruction("Value(data=2.0, grad=-3.0)")

    plan = ChapterShotPlan(
        chapter_id="ch1",
        shots=[
            VisualShot(
                shot_id="bad_shot",
                title="Show a single neuron as a node",
                educational_purpose="Test leak blocking",
                layout=ShotLayout.CENTERED_EQUATION,
                equation_terms=["L = a * b"],
                objects=[
                    VisualObject(id="o1", type=VisualObjectType.TEXT, text="Highlight backward arrows in the DAG")
                ],
            )
        ],
    )
    report = validate_shot_plan(plan)
    assert not report.passed
    assert sum(1 for i in report.issues if i.category == "director_instruction_leak") == 2


def test_invalid_edge_and_animation_targets_blocked():
    plan = ChapterShotPlan(
        chapter_id="ch1",
        shots=[
            VisualShot(
                shot_id="bad_graph",
                title="Broken Graph",
                educational_purpose="Test ref validation",
                layout=ShotLayout.FULL_GRAPH,
                nodes=[GraphNodeSpec(id="a", label="a"), GraphNodeSpec(id="b", label="b")],
                edges=[GraphEdgeSpec(id="e1", from_id="a", to_id="missing_node")],
                animations=[
                    AnimationEvent(id="a1", action=AnimationActionType.TRACE_EDGE, target_id="a"),
                    AnimationEvent(id="a2", action=AnimationActionType.REVEAL, target_id="ghost"),
                ],
            )
        ],
    )
    report = validate_shot_plan(plan)
    assert not report.passed
    cats = {i.category for i in report.issues}
    assert "invalid_edge_reference" in cats
    assert "invalid_edge_animation" in cats
    assert "invalid_animation_target" in cats


def test_valid_multi_shot_plan_passes_with_branching_topology():
    s1 = _sample_branching_shot()
    s2 = VisualShot(
        shot_id="s2_code",
        title="Value._backward in Action",
        educational_purpose="Connect source code to graph updates.",
        provenance="verified_source",
        layout=ShotLayout.CODE_WITH_GRAPH,
        start_ratio=0.6,
        end_ratio=1.0,
        character=ShotCharacter(visible=False),
        code_snippet={"path": "micrograd/engine.py", "start_line": 2, "code": "class Value:\n    def _backward():\n        self.grad += out.grad"},
        nodes=[
            GraphNodeSpec(id="x", label="x", node_kind="input", value_text="data: 2.0", initial_visible=True),
            GraphNodeSpec(id="out", label="out", node_kind="output", value_text="grad: 1.0", initial_visible=True),
        ],
        edges=[GraphEdgeSpec(id="e_xo", from_id="x", to_id="out", initial_visible=True)],
        animations=[
            AnimationEvent(id="evc1", action=AnimationActionType.HIGHLIGHT_CODE_LINES, target_id="code", offset_ratio=0.2, highlight_lines=[3, 4]),
            AnimationEvent(id="evc2", action=AnimationActionType.REVERSE_TRACE, target_id="e_xo", offset_ratio=0.5, pulse_label="+1.0"),
        ],
    )
    plan = ChapterShotPlan(chapter_id="ch1", shots=[s1, s2])
    report = validate_shot_plan(plan)
    assert report.passed
    assert report.shot_count == 2
    assert report.node_count == 6
    assert report.edge_count == 4
    assert report.distinct_layouts == ["code_with_graph", "full_graph"]
