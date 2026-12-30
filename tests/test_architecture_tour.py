from backend.models.architecture import ArchitectureArtifact, ArchitectureComponent, ArchitectureConnection
from backend.models.repository import RepositoryIdentity
from backend.models.storyboard import VideoChapter, VideoScene, SceneTemplate, NarrationSegment
from backend.orchestration.gitdiagram_planner import ensure_architecture_tour

def test_tour_covers_every_group_and_component_even_if_planner_skips_architecture():
    comps=[ArchitectureComponent(id=f"comp:n{i}",name=f"Node {i}",group=f"Group {i//7}") for i in range(15)]
    arch=ArchitectureArtifact(artifact_id="a",identity=RepositoryIdentity(owner="example",repo="repo",canonical_url="https://github.com/example/repo"),requested_commit_sha="a"*40,provider_name="gitdiagram_mcp",components=comps,mermaid_source="flowchart TD\nA-->B")
    base=VideoChapter(chapter_id="intro",order=1,title="Intro",learning_objective="Understand the project",explanation_scope="Intro",scenes=[VideoScene(scene_id="intro_s1",chapter_id="intro",template=SceneTemplate.MASCOT_INTRO,title="Intro",narration=[NarrationSegment(segment_id="s",text="An introduction.")])])
    chapters=ensure_architecture_tour([base],arch,{"ev:arch:gitdiagram":{}})
    tour=chapters[1]
    assert tour.scenes[0].template==SceneTemplate.DIAGRAM_OVERVIEW
    assert {cid for sc in tour.scenes for cid in sc.component_ids}=={c.id for c in comps}
    assert all(len(sc.component_ids)<=5 for sc in tour.scenes)
    assert all(b.trigger_phrase in sc.full_narration_text for sc in tour.scenes[1:] for b in sc.visual_beats)
    assert "GitDiagram" not in tour.scenes[0].full_narration_text
    assert "verified" not in tour.scenes[0].full_narration_text
    assert [ch.order for ch in chapters]==list(range(1,len(chapters)+1))

def test_required_progression_places_technology_after_actual_flow():
    from types import SimpleNamespace
    from backend.models.repository import Technology, TechnologyContext
    from backend.orchestration.curriculum import enforce_overview_progression
    def chapter(cid,tpl):
        return VideoChapter(chapter_id=cid,order=1,title=cid,learning_objective="Understand this chapter",explanation_scope="Test",scenes=[VideoScene(scene_id=cid,chapter_id=cid,template=tpl,title=cid)])
    technologies=[Technology(name="Python",category="language",source_file="github:languages",evidence="Python source",confidence=1,context=TechnologyContext.CORE_RUNTIME)]
    profile=SimpleNamespace(technologies=technologies,identity=SimpleNamespace(repo="example"),description="An example project")
    chapters=[chapter("outro",SceneTemplate.MASCOT_OUTRO),chapter("code",SceneTemplate.CODE_WALKTHROUGH),chapter("flow",SceneTemplate.USER_FLOW),chapter("intro",SceneTemplate.MASCOT_INTRO),chapter("diagram",SceneTemplate.DIAGRAM_OVERVIEW)]
    result=enforce_overview_progression(chapters,profile,{"ev:declared:pyproject":{}},technology_overrides={"Python":{"role":"Implements the core source."}})
    assert [c.scenes[0].template for c in result]==[SceneTemplate.MASCOT_INTRO,SceneTemplate.DIAGRAM_OVERVIEW,SceneTemplate.USER_FLOW,SceneTemplate.TECH_STACK,SceneTemplate.CODE_WALKTHROUGH,SceneTemplate.MASCOT_OUTRO]
    assert "Implements the core source" in result[3].scenes[0].full_narration_text

def test_user_journey_follows_real_edges_before_components():
    from backend.orchestration.gitdiagram_planner import build_user_journey
    comps=[ArchitectureComponent(id="actor",name="User",group="Outside the groups"),ArchitectureComponent(id="api",name="Backend",group="Runtime"),ArchitectureComponent(id="db",name="Database",group="Storage")]
    edges=[ArchitectureConnection(id="a",source_component_id="actor",target_component_id="api",label="sends query"),ArchitectureConnection(id="b",source_component_id="api",target_component_id="db",label="stores result")]
    arch=ArchitectureArtifact(artifact_id="a",identity=RepositoryIdentity(owner="example",repo="repo",canonical_url="https://github.com/example/repo"),requested_commit_sha="a"*40,provider_name="gitdiagram_mcp",components=comps,connections=edges,mermaid_source="flowchart TD\nactor-->api\napi-->db")
    journey=build_user_journey(arch)
    assert [x["target_id"] for x in journey]==["actor","api","db"]
    assert [(x["source_id"],x["target_id"]) for x in journey[1:]]==[("actor","api"),("api","db")]
    tour=ensure_architecture_tour([],arch,{"ev:arch:gitdiagram":{}})[0]
    intro=tour.scenes[0]
    assert intro.template==SceneTemplate.DIAGRAM_OVERVIEW
    assert "GitDiagram" not in intro.full_narration_text
    assert "sends query" in intro.full_narration_text
    assert intro.visual_beats[1].properties["edge_from"]=="actor"

def test_lip_events_are_word_specific_and_rests_are_timed():
    from backend.audio.visemes import build_mouth_events
    from backend.models.audio import WordTiming
    words=[WordTiming(word="map",start_seconds=.2,end_seconds=.65,duration_seconds=.45),WordTiming(word="food",start_seconds=1,end_seconds=1.45,duration_seconds=.45)]
    events=build_mouth_events(words,total_duration_seconds=2,offset_seconds=.1)
    assert [m.state for m in events if m.word=="map"]==["closed","wide_open","closed"]
    assert any(m.state=="rounded" and m.word=="food" for m in events)
    assert any(m.state=="rest" and .74<=m.time_seconds<=.76 for m in events)
    assert events[-1].state=="rest" and abs(events[-1].time_seconds-1.55)<.02
    assert all(a.time_seconds<=b.time_seconds for a,b in zip(events,events[1:]))


def test_missing_model_citation_keeps_diagram_grounded_explanation():
    import asyncio
    from types import SimpleNamespace
    from backend.orchestration.gitdiagram_planner import draft_component_explanations
    arch=ArchitectureArtifact(artifact_id="a", identity=RepositoryIdentity(owner="example",repo="repo",canonical_url="https://github.com/example/repo"),requested_commit_sha="a"*40,provider_name="gitdiagram_mcp",components=[ArchitectureComponent(id="auth",name="Authentication routes",group="Backend")],mermaid_source="flowchart TD\na[Auth]")
    class Router:
        async def route_structured(self, **kwargs):
            assert "ev:arch:gitdiagram" in kwargs["user_payload"]["components"][0]["allowed_evidence_ids"]
            draft=kwargs["response_model"].model_validate({"components":[{"component_id":"auth","narration":"Handles sign-in requests from the client.","evidence_ids":[]}]})
            return SimpleNamespace(result=SimpleNamespace(data=draft))
    roles=asyncio.run(draft_component_explanations(Router(),arch,{"ev:arch:gitdiagram":{}},None,usage_tracker=None,repository_id="example/repo",commit_sha="a"*40))
    assert roles["auth"].evidence_ids==["ev:arch:gitdiagram"]
    tour=ensure_architecture_tour([],arch,{"ev:arch:gitdiagram":{}},role_overrides=roles)[0]
    assert "Handles sign-in requests" in tour.scenes[1].full_narration_text
