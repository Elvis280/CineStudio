"""Bridge validated structured visual data to the existing shot renderer.

No new LLM call. Static paths are visibly distinguished from narrated illustrations.
"""
from __future__ import annotations

import re
from typing import Any
from backend.intelligence.shot_validator import validate_shot_plan, looks_like_director_instruction, is_placeholder_label
from backend.models.shots import AnimationEvent, ChapterShotPlan, GraphNodeSpec, GraphEdgeSpec, VisualShot

SAFE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def valid_label(value: str | None, limit: int = 64) -> bool:
    return bool(value and len(value) <= limit and not is_placeholder_label(value)
                and not looks_like_director_instruction(value) and "<" not in value and ">" not in value)


def build_graph_shot(chapter_id: str, title: str, narration: str, *,
                     graph_nodes: list[GraphNodeSpec] | None = None,
                     graph_edges: list[GraphEdgeSpec] | None = None,
                     graph_events: list[AnimationEvent] | None = None,
                     flow_steps: list[dict] | None = None,
                     semantic: dict | None = None) -> list[VisualShot]:
    """Select a narration-relevant static path, a structured illustration, or a linear fallback."""
    nodes, edges, events = [], [], []
    provenance = "illustrative_example"
    subtitle = "Narration illustration"
    # Model-provided illustrative graph: preserve the actual fork/merge topology.
    raw_nodes, raw_edges = graph_nodes or [], graph_edges or []
    if 2 <= len(raw_nodes) <= 7 and 1 <= len(raw_edges) <= 10:
        ids = {n.id for n in raw_nodes}
        edge_ids = {e.id for e in raw_edges}
        if (len(ids) == len(raw_nodes) and len(edge_ids) == len(raw_edges)
            and not ids.intersection(edge_ids)
            and all(SAFE_ID.fullmatch(i) for i in ids | edge_ids)
            and all(valid_label(n.label,32) and all(v is None or valid_label(v,48) for v in (n.value_text,n.secondary_text)) for n in raw_nodes)
            and all(e.from_id in ids and e.to_id in ids and e.from_id != e.to_id and (e.label is None or valid_label(e.label,20)) for e in raw_edges)):
            nodes = [n.model_copy(update={"initial_visible":False,"x":None,"y":None}) for n in raw_nodes]
            edges = [e.model_copy(update={"initial_visible":False,"is_inferred":False}) for e in raw_edges]
            for ev in (graph_events or [])[:18]:
                if (ev.action.value in {"trace_edge","reverse_trace"} and ev.target_id in edge_ids
                    and (ev.pulse_label is None or valid_label(ev.pulse_label,20))):
                    events.append(ev.model_copy(update={"time_seconds":None,"offset_ratio":0.4+0.5*ev.offset_ratio}))
                elif (ev.action.value == "update_value" and ev.target_id in ids
                      and any(v is not None for v in (ev.new_value,ev.new_secondary_value))
                      and all(v is None or valid_label(v,48) for v in (ev.new_value,ev.new_secondary_value))):
                    events.append(ev.model_copy(update={"time_seconds":None,"offset_ratio":0.4+0.5*ev.offset_ratio}))
    # Only depict a static path if the actual narration mentions its root.
    if not nodes:
        text = (title+" "+narration).lower()
        for flow in (semantic or {}).get("flows", []):
            steps = flow.get("steps", [])
            entry = str(flow.get("entry",{}).get("symbol") or "").split(".")[-1].lower()
            if len(entry) < 3 or not re.search(r"\b"+re.escape(entry)+r"\b",text):
                continue
            selected = [s for s in steps if not s.get("boundary") and valid_label(s.get("label"),32)][:6]
            lookup = {s["id"]:f"n{i}" for i,s in enumerate(selected)}
            pairs = []
            for link in flow.get("links", []):
                a,b=link["source"],link["target"]
                if a in lookup and b in lookup and a != b and (a,b) not in pairs:
                    pairs.append((a,b))
            if len(selected) < 2 or not pairs:
                continue
            active = {s for pair in pairs for s in pair}
            nodes = [GraphNodeSpec(id=lookup[s["id"]],label=s["label"],node_kind="component",
                      color_role="input" if s["id"]==selected[0]["id"] else "neutral") for s in selected if s["id"] in active]
            edges = [GraphEdgeSpec(id=f"e{i}",from_id=lookup[a],to_id=lookup[b],is_inferred=True) for i,(a,b) in enumerate(pairs[:8])]
            provenance = "static_approximation"
            subtitle = "Static call relationships; not a runtime trace"
            break
    if not nodes:
        steps = (flow_steps or [])[:5]
        if len(steps)<2 or any(not valid_label(s.get("label"),32) for s in steps):
            return []
        nodes = [GraphNodeSpec(id=f"n{i}",label=s["label"],node_kind="component",
                  color_role="input" if i==0 else "output" if i==len(steps)-1 else "neutral",
                  value_text=s.get("value_example") if valid_label(s.get("value_example"),32) else None)
                 for i,s in enumerate(steps)]
        edges = [GraphEdgeSpec(id=f"e{i}",from_id=f"n{i}",to_id=f"n{i+1}") for i in range(len(nodes)-1)]
    reveal = [AnimationEvent(id=f"reveal{i}",action="reveal",target_id=n.id,
                            offset_ratio=0.06+0.23*i/max(1,len(nodes)-1),duration_seconds=0.35) for i,n in enumerate(nodes)]
    draw = [AnimationEvent(id=f"draw{i}",action="draw",target_id=e.id,
                          offset_ratio=0.30+0.09*i/max(1,len(edges)-1),duration_seconds=0.35) for i,e in enumerate(edges)]
    if not events:
        events = [AnimationEvent(id=f"pulse{i}",action="trace_edge",target_id=e.id,offset_ratio=0.45+0.4*i/max(1,len(edges)-1),
                                pulse_label=None,duration_seconds=0.65) for i,e in enumerate(edges)]
    events = [e.model_copy(update={"id":f"event{i}"}) for i,e in enumerate(events)]
    safe_ch = re.sub(r"[^A-Za-z0-9_-]","_",chapter_id)[:48]
    shot=VisualShot(shot_id=f"flow_{safe_ch}",title=title if valid_label(title,70) else "Execution flow",
        subtitle=subtitle,educational_purpose="Illustrate the narration with real structured objects",
        layout="full_graph",provenance=provenance,nodes=nodes,edges=edges,animations=reveal+draw+events)
    return [shot] if validate_shot_plan(ChapterShotPlan(chapter_id=chapter_id,shots=[shot])).passed else []


def time_shots(shots: list[VisualShot], duration: float, *, subtitles: list[dict] | None = None) -> list[dict[str, Any]]:
    """Map contiguous normalized shot timing into exact scene duration."""
    if not shots or duration<=0:
        return []
    result=[]
    cursor=0.0
    for i, shot in enumerate(shots):
        end=round(duration*(i+1)/len(shots),3)
        timed=[]
        for event in shot.animations:
            phrase=(event.trigger_phrase or "").casefold().strip()
            matches=[float(s.get("start_seconds",0)) for s in (subtitles or [])
                     if phrase and phrase in str(s.get("text","")).casefold() and cursor<=float(s.get("start_seconds",0))<end]
            if matches:
                timed.append(event.model_copy(update={"time_seconds":round(matches[0]-cursor,3)}))
            else:
                timed.append(event)
        model=shot.model_copy(update={"start_seconds":cursor,"duration_seconds":round(end-cursor,3),"animations":timed})
        result.append(model.model_dump(mode="json",exclude_none=True))
        cursor=end
    return result
