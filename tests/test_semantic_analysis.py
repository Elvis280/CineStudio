"""Offline semantic Milestone 2 tests; no target code or LLM executed."""
from pathlib import Path
import pytest
from backend.intelligence.semantic_analysis import analyze_sources, SemanticLimits, semantic_context
from backend.intelligence.semantic_parsers import parse_source, parser_version
from backend.models.knowledge_graph import KnowledgeGraph, AnalysisCoverage, EdgeType, GraphEvidenceClassification
from backend.models.repository import RepositoryIdentity
from backend.graph.validator import validate_knowledge_graph
from backend.storage.database import RepositoryDatabase

def graph(commit="a"):
    return KnowledgeGraph(graph_id=commit, identity=RepositoryIdentity(owner="example", repo="fixture",
        canonical_url="https://github.com/example/fixture"), commit_sha=commit,
        coverage=AnalysisCoverage(repository_indexing_status="complete"))

SOURCES = {
    "src/app.py": b"from fastapi import FastAPI\nfrom utils import process as run\napp = FastAPI()\n@app.get('/test')\nasync def handle():\n    return run()\n",
    "src/utils.py": b"def process():\n    return process()\ndef helper():\n    return missing()\n",
    "src/other.py": b"def process():\n    raise RuntimeError('not executed')\n"
}

def test_python_graph_precise_import_cycle_and_boundaries():
    kg=graph()
    stats=analyze_sources(kg,SOURCES)
    assert stats["files_analyzed"]==3 and stats["entry_points"]==1
    by_id={n.id:n for n in kg.nodes}
    calls=[e for e in kg.edges if e.edge_type==EdgeType.CALLS]
    assert any(by_id[e.source_id].label=="handle" and by_id[e.target_id].properties["path"]=="src/utils.py" and
               e.evidence_classification==GraphEvidenceClassification.STATICALLY_RESOLVED for e in calls)
    assert any(e.source_id==e.target_id for e in calls)
    assert any(e.evidence_classification==GraphEvidenceClassification.UNRESOLVED for e in calls)
    assert not validate_knowledge_graph(kg)
    assert stats["flows"][0]["kind"]=="static_approximation"
    assert len(stats["flows"][0]["steps"])<6
    assert semantic_context(kg,"handle")["symbols"][0]["name"]=="handle"

def test_cache_reuse_and_recompute(tmp_path:Path):
    db=RepositoryDatabase(tmp_path/"semantic.db"); db.initialize()
    a=graph("a"); b=graph("b"); c=graph("c")
    assert analyze_sources(a,SOURCES,database=db)["cache_misses"]==3
    assert analyze_sources(b,SOURCES,database=db)["cache_hits"]==3
    updated={**SOURCES,"src/utils.py":b"def replacement():\n    pass\n"}
    stats=analyze_sources(c,updated,database=db)
    assert stats["cache_hits"]==2 and stats["cache_misses"]==1
    call=[e for e in c.edges if e.edge_type==EdgeType.CALLS and e.label=="run"][0]
    assert call.evidence_classification==GraphEvidenceClassification.UNRESOLVED
    db.save_knowledge_graph(c)
    loaded=db.get_latest_knowledge_graph("example","fixture","c")
    assert loaded.coverage.semantic["commit_sha"]=="c"
    assert not validate_knowledge_graph(loaded)

def test_no_ambiguous_short_name_guess_and_repeat_enrichment():
    kg=graph()
    sources={"a.py":b"def work():\n    return 1\ndef work():\n    return 2\ndef f():\n    work()\n"}
    analyze_sources(kg,sources)
    assert next(e for e in kg.edges if e.edge_type==EdgeType.CALLS).evidence_classification==GraphEvidenceClassification.UNRESOLVED
    size=(len(kg.nodes),len(kg.edges))
    analyze_sources(kg,sources)
    assert size==(len(kg.nodes),len(kg.edges))

def test_limits_and_degradation():
    kg=graph()
    stats=analyze_sources(kg,{"bad.py":b"def", "big.py":b"x"*90, "other.txt":b"text", "bin.py":b"\0"},limits=SemanticLimits(max_file_bytes=30))
    assert stats["files_analyzed"]==0
    assert stats["truncation_reasons"]["syntax_error"]==1
    assert stats["truncation_reasons"]["oversized"]==1
    assert not validate_knowledge_graph(kg)

def test_tree_sitter_optional_and_typescript():
    raw="export interface Point { x: number }\nexport function move(p: Point) { return p.x; }"
    parsed=parse_source(raw,"typescript","src/point.ts")
    if parser_version("typescript")=="unavailable":
        assert parsed["status"]=="parser_unavailable"
        return
    assert parsed["status"]=="ok"
    assert {s["kind"] for s in parsed["symbols"]} >= {"interface","function"}
    kg=graph()
    stats=analyze_sources(kg,{"src/point.ts":raw.encode(),"src/use.ts":b"import { move as go } from './point';\nfunction run() { return go({x: 1}); }"})
    assert stats["files_analyzed"]==2
    assert any(e.edge_type==EdgeType.CALLS and e.evidence_classification==GraphEvidenceClassification.STATICALLY_RESOLVED for e in kg.edges)

def test_package_entry_points_and_python_main():
    kg=graph()
    data=analyze_sources(kg,{"package.json":b'{"scripts":{"test":"node test.js"},"bin":"cli.js"}',
                             "main.py":b"def main():\n    pass\nif __name__ == '__main__':\n    main()"})
    assert data["entry_points"]==3
    assert "node test.js" not in str(data)

def test_shadowed_python_callable_and_depth_limit():
    kg=graph()
    source={"a.py":b"def f():\n    pass\ndef g(f):\n    f()\nif __name__ == '__main__':\n    g(f)\n"}
    stats=analyze_sources(kg,source,limits=SemanticLimits(max_depth=1))
    assert any(e.edge_type==EdgeType.CALLS and e.label=="f" and
               e.evidence_classification==GraphEvidenceClassification.UNRESOLVED for e in kg.edges)
    assert stats["flows"][0]["truncated"]

def test_javascript_express_and_tsx_entries():
    if parser_version("javascript")=="unavailable" or parser_version("tsx")=="unavailable":
        pytest.skip("optional tree-sitter grammar not installed")
    a=parse_source("import express from 'express'; const app=express(); function handler(req,res){} app.get('/x',handler);",
                   "javascript","server.js")
    assert a["status"]=="ok" and any(e["kind"]=="express_route" for e in a["entries"])
    b=parse_source("import React from 'react'; export function Panel(){return <div>ok</div>}", "tsx","app/page.tsx")
    assert b["status"]=="ok" and {e["kind"] for e in b["entries"]}>={"react_component","nextjs_convention"}

@pytest.mark.asyncio
async def test_recorded_pinned_commit_and_github_source_fetch(tmp_path):
    import httpx
    from backend.config import Settings
    from backend.models.repository import RepositoryProfile, RepositoryMetadata, RepositoryFile
    from backend.intelligence.semantic_analysis import analyze_profile
    import base64
    kg=graph("a"*40)
    profile=RepositoryProfile(identity=kg.identity,commit_sha=kg.commit_sha,
        metadata=RepositoryMetadata(identity=kg.identity,default_branch="main",commit_sha=kg.commit_sha),
        files=[RepositoryFile(path="src/app.py",size=100,is_entrypoint=True)])
    settings=Settings(github_token=None,database_path=tmp_path/"semantic.db",max_index_files=10,
       max_file_size_bytes=10000,max_total_download_bytes=10000)
    db=RepositoryDatabase(settings.database_path); db.initialize()
    requests=[]
    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(200,json={"size":len(SOURCES["src/app.py"]),"encoding":"base64",
            "content":base64.b64encode(SOURCES["src/app.py"]).decode()})
    result=await analyze_profile(profile,kg,settings,db,transport=httpx.MockTransport(handler))
    assert result["files_analyzed"]==1 and result["entry_points"]==1
    assert len(requests)==1 and "ref="+"a"*40 in requests[0]
    assert all("api.github.com" in req for req in requests)




def test_commonjs_literal_requires_create_import_edges():
    if parser_version("javascript") == "unavailable":
        pytest.skip("optional tree-sitter grammar not installed")
    source = "const app = require('./app'); module.exports = require('./lib'); require(variable);"
    data = parse_source(source, "javascript", "index.js")
    imports = {r["target"] for r in data["references"] if r["kind"] == "imports"}
    assert imports == {"./app", "./lib"}
    shadowed = parse_source("function require(x) { return x }; require('./ignored');", "javascript", "index.js")
    assert not [r for r in shadowed["references"] if r["kind"] == "imports"]
