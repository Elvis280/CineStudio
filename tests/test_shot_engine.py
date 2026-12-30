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


# --- Merged from test_semantic_shots.py ---
from backend.intelligence.semantic_shots import build_graph_shot, time_shots
from backend.intelligence.visual_validator import validate_timeline_visuals
from backend.models.storyboard import VideoScene, SceneTemplate


def _semantic_fixture():
    nodes = [GraphNodeSpec(id=i, label=i, value_text=val) for i, val in [("x", "2"), ("w", "3"), ("u", "6"), ("v", "3"), ("y", "9")]]
    pairs = [("x", "u"), ("w", "u"), ("x", "v"), ("u", "y"), ("v", "y")]
    edges = [GraphEdgeSpec(id=f"e{i}", from_id=a, to_id=b) for i, (a, b) in enumerate(pairs)]
    events = [
        AnimationEvent(id="r1", action="reverse_trace", target_id="e0", pulse_label="3", offset_ratio=0.7),
        AnimationEvent(id="r2", action="reverse_trace", target_id="e2", pulse_label="1", offset_ratio=0.8),
        AnimationEvent(id="r3", action="update_value", target_id="x", new_secondary_value="grad: 4", offset_ratio=0.9),
    ]
    return nodes, edges, events


def test_graph_bridge_preserves_fork_merge_and_reverse():
    n, e, a = _semantic_fixture()
    shots = build_graph_shot("chapter1", "Branching gradient", "Walk through the branches.", graph_nodes=n, graph_edges=e, graph_events=a)
    assert len(shots) == 1
    shot = shots[0]
    assert sum(edge.from_id == "x" for edge in shot.edges) == 2
    assert sum(edge.to_id == "y" for edge in shot.edges) == 2
    assert any(ev.action.value == "reverse_trace" for ev in shot.animations)
    scene = VideoScene(scene_id="s", chapter_id="c", template=SceneTemplate.USER_FLOW, title="Branching", shots=shots)
    loaded = VideoScene.model_validate_json(scene.model_dump_json())
    raw = time_shots(loaded.shots, 17)
    assert raw[0]["duration_seconds"] == 17
    report = validate_timeline_visuals({"scenes": [{"scene_id": "s", "template": "user_flow", "duration_seconds": 17, "shots": raw}]})
    assert report.passed


def test_unsafe_or_instruction_node_does_not_enter_renderer():
    n, e, a = _semantic_fixture()
    n[0].label = "Draw a graph"
    assert not build_graph_shot("c", "Graph", "Narration", graph_nodes=n, graph_edges=e, graph_events=a)
    shot = VisualShot(shot_id="unsafe'foo", title="Graph", educational_purpose="test", layout="full_graph", nodes=n, edges=e)
    report = validate_timeline_visuals({"scenes": [{"scene_id": "s", "template": "user_flow", "duration_seconds": 17, "shots": time_shots([shot], 17)}]})
    assert not report.passed
    assert any(i.category == "director_instruction_leak" for i in report.issues)


def test_legacy_director_instruction_leak_is_critical():
    report = validate_timeline_visuals({
        "scenes": [{"scene_id": "s", "template": "mascot_intro", "duration_seconds": 2, "visual_beats": [{"title": "Draw a DAG", "detail": "Nodes"}]}]
    })
    assert not report.passed


def test_static_graph_only_selected_for_relevant_narration():
    flow = {"entry": {"symbol": "handle"}, "steps": [{"id": "a", "label": "handle"}, {"id": "b", "label": "load"}], "links": [{"source": "a", "target": "b"}]}
    assert not build_graph_shot("s", "Other", "Other topic", semantic={"flows": [flow]})
    shots = build_graph_shot("s", "Handler", "Call handle next", semantic={"flows": [flow]})
    assert shots[0].provenance == "static_approximation" and shots[0].edges[0].is_inferred


def test_legacy_visual_directions_from_real_replay_are_removed():
    from backend.intelligence.visual_validator import strip_legacy_director_text
    scene = {
        "visual_beats": [
            {"title": "Neural net demo", "detail": "Point to notebook showing binary classification example"},
            {"title": "Backprop inside", "detail": "Side\u2011by\u2011side forward and backward passes"},
            {"title": "Scalar values", "detail": "Gradients measure local sensitivity"},
        ]
    }
    assert strip_legacy_director_text(scene) == 2
    assert scene["visual_beats"][0]["title"] == "Scalar values"
