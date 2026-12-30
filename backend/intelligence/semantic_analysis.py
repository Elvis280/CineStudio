"""Static semantic graph enrichment using the existing repository KG and SQLite.

Only commit-pinned, indexed inputs are accepted in the pipeline; pure fixture input
is supported for deterministic tests. Resolution is a static approximation, not
a verified runtime trace. No LLM or target application execution is performed.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
import hashlib
import time
from pathlib import PurePosixPath
from typing import Any, Callable

from backend.graph.builder import file_node_id
from backend.ingestion.github_client import GitHubClient
from backend.intelligence.semantic_parsers import SCHEMA_VERSION, language_for, parse_source, parser_version
from backend.intelligence.source_excerpts import is_binary_or_generated
from backend.models.knowledge_graph import (
    EdgeType, GraphEdge, GraphEvidence, GraphEvidenceClassification as EC,
    GraphNode, KnowledgeGraph, NodeType,
)


@dataclass(frozen=True)
class SemanticLimits:
    max_files: int = 30
    max_file_bytes: int = 128_000
    max_bytes: int = 1_000_000
    max_seconds: float = 20
    max_depth: int = 5
    max_flow_nodes: int = 30
    max_flows: int = 12


def _id(prefix: str, *parts: str) -> str:
    return prefix + ":" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:24]


def _path_ok(path: str) -> bool:
    p = PurePosixPath(path)
    return bool(path and not p.is_absolute() and not any(
        x in {"..", ".venv", "venv", "node_modules", "vendor", "dist", "build", "__pycache__", ".git"} for x in p.parts
    ) and not any(x in path.lower() for x in (".min.js", "_pb2.py", ".generated.")))


def _module(path: str) -> str:
    p = PurePosixPath(path)
    parts = list(p.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts.pop(0)
    if parts[-1:] in (["__init__"], ["index"]):
        parts.pop()
    return ".".join(parts)


def _priority(file: Any) -> tuple:
    p = PurePosixPath(file.path)
    parts = {part.casefold() for part in p.parts[:-1]}
    if parts & {"tests", "test", "examples", "docs", "benchmarks", "ui"}:
        tier = 6
    elif file.is_entrypoint or p.stem.casefold() in {"main", "app", "server", "index", "__main__"}:
        tier = 0
    elif p.stem.casefold() in {"api", "client", "router", "routes", "db", "redis", "database", "contract"}:
        tier = 1
    elif parts & {"routes", "controllers", "services", "models", "workers", "queues", "middleware", "handlers", "repositories", "lib", "hooks"}:
        tier = 2
    elif file.is_manifest:
        tier = 3
    elif file.is_config or ".config." in p.name:
        tier = 5
    else:
        tier = 4
    return (tier, len(p.parts), file.path)


async def analyze_profile(profile: Any, kg: KnowledgeGraph, settings: Any, database: Any,
                          *, cancelled: Callable[[], bool] = lambda: False,
                          limits: SemanticLimits | None = None, transport: Any = None) -> dict:
    """Bounded GitHub-client retrieval pinned to the indexed commit."""
    limits = limits or SemanticLimits(max_files=settings.semantic_max_files,
        max_file_bytes=min(settings.semantic_max_file_bytes, settings.max_file_size_bytes),
        max_bytes=min(settings.semantic_max_bytes, settings.max_total_download_bytes),
        max_seconds=settings.semantic_max_seconds, max_depth=settings.semantic_max_depth,
        max_flow_nodes=settings.semantic_max_flow_nodes)
    start = time.monotonic()
    indexed = [f for f in profile.files if f.included and f.entry_type == "blob"]
    candidates = sorted((f for f in indexed if language_for(f.path) and _path_ok(f.path)), key=_priority)
    sources: dict[str, bytes] = {}
    failures: dict[str, int] = defaultdict(int)
    total = 0
    eligible = candidates[:limits.max_files]
    failures["file_limit"] = len(candidates) - len(eligible)
    failures["unsupported_or_excluded"] = len(indexed)-len(candidates)
    if eligible:
        async with GitHubClient(settings, transport=transport) as client:
            # Four concurrent reads per wave. Reserve their maximum response
            # sizes before dispatch so concurrency cannot exceed the byte cap.
            position = 0
            async def read_file(f, cap, duration):
                try:
                    return await asyncio.wait_for(
                        client.get_file_content(profile.identity, f.path, profile.commit_sha,
                                                max_size_bytes=cap), timeout=duration)
                except Exception:
                    return None

            while position < len(eligible):
                if cancelled():
                    raise asyncio.CancelledError("Semantic analysis cancelled")
                duration = limits.max_seconds - (time.monotonic() - start)
                remaining = limits.max_bytes - total
                if remaining <= 0 or duration <= 0:
                    failures["byte_or_time_limit"] += len(eligible) - position
                    break
                batch = []
                reserved = 0
                while position < len(eligible) and len(batch) < 4:
                    f = eligible[position]
                    if f.size is not None and f.size > limits.max_file_bytes:
                        failures["oversized"] += 1
                        position += 1
                        continue
                    available = remaining - reserved
                    # Allow a small size-estimation margin while reserving the
                    # entire request cap before sending concurrent requests.
                    desired = min(limits.max_file_bytes, max(4096, f.size + 1024) if f.size is not None else limits.max_file_bytes)
                    if available <= 0 or (f.size is not None and f.size > available):
                        if batch:
                            break
                        failures["byte_or_time_limit"] += 1
                        position += 1
                        continue
                    cap = min(desired, available)
                    batch.append((f, cap))
                    reserved += cap
                    position += 1
                if not batch:
                    continue
                results = await asyncio.gather(*(read_file(f, cap, duration) for f, cap in batch))
                for (f, cap), raw in zip(batch, results, strict=True):
                    if raw is None or len(raw) > cap:
                        failures["retrieval_failed"] += 1
                        continue
                    sources[f.path] = raw
                    total += len(raw)
    return analyze_sources(kg, sources, database=database, limits=limits, cancelled=cancelled,
                           discovered=len(indexed), prior_failures=dict(failures), started=start)


def analyze_sources(kg: KnowledgeGraph, sources: dict[str, bytes], *, database: Any = None,
                    limits: SemanticLimits = SemanticLimits(), cancelled: Callable[[], bool] = lambda: False,
                    discovered: int | None = None, prior_failures: dict | None = None,
                    started: float | None = None) -> dict:
    start = started if started is not None else time.monotonic()
    failures = defaultdict(int, prior_failures or {})
    repo = kg.identity.full_name.lower()
    parsed: dict[str, tuple[str, str, dict]] = {}
    total = hits = misses = 0
    for index, (path, raw) in enumerate(sources.items()):
        if cancelled():
            raise asyncio.CancelledError("Semantic analysis cancelled")
        lang = language_for(path)
        if index >= limits.max_files:
            failures["file_limit"] += 1
            continue
        if not lang or not _path_ok(path) or is_binary_or_generated(path, raw):
            failures["unsupported_or_excluded"] += 1
            continue
        if len(raw) > limits.max_file_bytes or total + len(raw) > limits.max_bytes:
            failures["oversized"] += 1
            continue
        if time.monotonic() - start >= limits.max_seconds:
            failures["time_limit"] += 1
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            failures["encoding"] += 1
            continue
        total += len(raw)
        if lang in {"javascript", "typescript", "tsx"} and any(len(line) > 16000 for line in text.splitlines()):
            failures["minified"] += 1
            continue
        digest = hashlib.sha256(raw).hexdigest()
        key = _id("parse", repo, path, digest, lang, parser_version(lang), SCHEMA_VERSION)
        data = database.get_semantic_parse(key) if database else None
        if data is not None:
            hits += 1
            if database:
                database.save_semantic_parse(key, repo, kg.commit_sha, data)
        else:
            misses += 1
            data = parse_source(text, lang, path)
            if database and data["status"] == "ok":
                database.save_semantic_parse(key, repo, kg.commit_sha, data)
        if data["status"] != "ok":
            failures[data["status"]] += 1
            continue
        parsed[path] = (lang, digest, data)

    # Replace only our own enrichment. Preserve all original architecture and legacy nodes.
    old = {n.id for n in kg.nodes if n.properties.get("semantic_origin") == SCHEMA_VERSION}
    kg.nodes = [n for n in kg.nodes if n.id not in old]
    kg.edges = [e for e in kg.edges if e.source_id not in old and e.target_id not in old
                and e.properties.get("semantic_origin") != SCHEMA_VERSION]
    nodes = {n.id: n for n in kg.nodes}
    edges = {e.id for e in kg.edges}
    symbols: dict[tuple[str, str], list[str]] = defaultdict(list)
    modules: dict[str, list[str]] = defaultdict(list)
    module_ids: dict[str, str] = {}
    entries: list[dict] = []

    def ev(path: str, line: int, status: EC, detail: str, confidence: float = 1.0) -> GraphEvidence:
        return GraphEvidence(source=path, source_path=path, classification=status, confidence=confidence,
                             detail=f"{detail}; line {line}; commit {kg.commit_sha}")

    def node(nid: str, typ: NodeType, label: str, path: str, line: int, props: dict, status=EC.DIRECTLY_OBSERVED) -> bool:
        if nid in nodes:
            return True
        if len(kg.nodes) >= kg.coverage.max_nodes_limit:
            failures["graph_node_limit"] += 1
            return False
        n = GraphNode(id=nid, node_type=typ, label=label, evidence_classification=status,
                      properties={"semantic_origin": SCHEMA_VERSION, "path": path, "line_start": line,
                                  "commit_sha": kg.commit_sha, **props},
                      evidence=[ev(path, line, status, "Static syntax")])
        nodes[nid] = n
        kg.nodes.append(n)
        return True

    def edge(src: str, tgt: str, kind: EdgeType, path: str, line: int, status: EC,
             *, label: str | None = None, origin="static_syntax") -> bool:
        if src not in nodes or tgt not in nodes:
            return False
        eid = _id("sem-edge", src, tgt, kind.value, path, str(line), label or "")
        if eid in edges:
            return True
        if len(kg.edges) >= kg.coverage.max_edges_limit:
            failures["graph_edge_limit"] += 1
            return False
        edges.add(eid)
        resolution = {EC.DIRECTLY_OBSERVED: "observed", EC.STATICALLY_RESOLVED: "static",
                      EC.PROVIDER_INFERRED: "inferred", EC.UNRESOLVED: "unresolved", EC.DECLARED: "declared"}[status]
        kg.edges.append(GraphEdge(id=eid, source_id=src, target_id=tgt, edge_type=kind, label=label,
            evidence_classification=status,
            properties={"semantic_origin": SCHEMA_VERSION, "origin": origin, "resolution": resolution,
                        "confidence_category": "high" if resolution in {"observed", "static"} else "uncertain",
                        "path": path, "line": line, "commit_sha": kg.commit_sha},
            evidence=[ev(path, line, status, kind.value, 1.0 if resolution == "observed" else 0.7 if resolution == "static" else 0.3)]))
        return True

    for path, (lang, digest, data) in parsed.items():
        mid = _id("semantic-module", path)
        if not node(mid, NodeType.MODULE, _module(path) or path, path, 1, {"language": lang, "content_hash": digest, "kind": "module"}):
            continue
        modules[_module(path)].append(path)
        module_ids[path] = mid
        fid = file_node_id(path)
        if fid in nodes and nodes[fid].properties.get("path", path) == path:
            edge(fid, mid, EdgeType.CONTAINS, path, 1, EC.DIRECTLY_OBSERVED)
        for s in data["symbols"]:
            sid = _id("semantic-symbol", path, s["qualified"], str(s["line"]))
            typ = NodeType.CLASS if s["kind"] == "class" else NodeType.TYPE if s["kind"] in {"interface", "type"} else NodeType.FUNCTION
            if node(sid, typ, s["qualified"], path, s["line"], {"language": lang, "content_hash": digest, **s, "line_end": s["end"]}):
                symbols[path, s["qualified"]].append(sid)
    for path, (_, _, data) in parsed.items():
        if path not in module_ids:
            continue
        for s in data["symbols"]:
            sid = _id("semantic-symbol", path, s["qualified"], str(s["line"]))
            parents = symbols.get((path, s["parent"]), [])
            edge(parents[0] if len(parents) == 1 else module_ids[path], sid, EdgeType.CONTAINS, path, s["line"], EC.DIRECTLY_OBSERVED)

    def unique(path: str, name: str) -> str | None:
        vals = symbols.get((path, name), [])
        return vals[0] if len(vals) == 1 else None

    def target_module(path: str, target: str, language: str) -> tuple[str | None, str]:
        if language == "python":
            mod = target
            if mod.startswith("."):
                relative = len(mod) - len(mod.lstrip("."))
                parent = _module(path).split(".")
                if PurePosixPath(path).name != "__init__.py":
                    parent = parent[:-1]
                if relative > len(parent) + 1:
                    return None, ""
                mod = ".".join(parent[:len(parent)-relative+1] + [mod.lstrip(".")]).strip(".")
            parts = mod.split(".")
            for i in range(len(parts), 0, -1):
                match = modules.get(".".join(parts[:i]), [])
                if len(match) == 1:
                    return match[0], ".".join(parts[i:])
                if match:
                    return None, ""
            return None, ""
        mod, _, member = target.partition("#")
        if mod.startswith("."):
            import posixpath
            base = posixpath.normpath(posixpath.join(posixpath.dirname(path), mod))
            match = [p for p in module_ids if p == base or str(PurePosixPath(p).with_suffix("")) == base or str(PurePosixPath(p).parent) == base and PurePosixPath(p).stem == "index"]
            if len(match) == 1:
                return match[0], member
        return None, ""

    for path, (lang, _, data) in parsed.items():
        if cancelled():
            raise asyncio.CancelledError("Semantic analysis cancelled")
        if path not in module_ids:
            continue
        aliases: dict[str, list[tuple[str, str]]] = defaultdict(list)
        bound_names = {(b["scope"], b["name"]) for b in data.get("bindings", [])}
        classes = {s["qualified"] for s in data["symbols"] if s["kind"] == "class"}
        for r in data["references"]:
            if r["kind"] == "imports" and not r["source"] and r.get("alias"):
                aliases[r["alias"]].append(target_module(path, r["target"], lang))

        def resolve(name: str, scope: str) -> str | None:
            if not name or any(x in name for x in ("(", "[", " ", "{")):
                return None
            if name.startswith("self.") and "." in scope:
                return unique(path, scope.rsplit(".", 1)[0] + "." + name[5:])
            # Imports may only resolve when the alias is unique and has an indexed module.
            first, _, tail = name.partition(".")
            scope_parts = scope.split(".") if scope else []
            # Conservative shadow detection: any assignment/parameter/local import prevents
            # resolving the callable as an unshadowed module-level definition.
            for i in range(len(scope_parts), -1, -1):
                lexical = ".".join(scope_parts[:i])
                if lexical in classes and lexical != scope:
                    continue
                if (lexical, first) in bound_names:
                    return None
                if i and any(r["kind"] == "imports" and r.get("alias") == first
                             and r["source"] == lexical for r in data["references"]):
                    return None
            if first in aliases:
                if any(symbols.get((path, ".".join(scope_parts[:i]+[first]))) for i in range(len(scope_parts), -1, -1)):
                    return None
                vals = aliases[first]
                if len(vals) == 1 and vals[0][0]:
                    mod, member = vals[0]
                    q = ".".join(s for s in [member, tail] if s)
                    return unique(mod, q) if q else module_ids.get(mod)
                return None
            # No repository-wide short-name guessing.
            for i in range(len(scope_parts), -1, -1):
                if ".".join(scope_parts[:i]) in classes and i != len(scope_parts):
                    continue
                q = ".".join(scope_parts[:i] + [name])
                matches = symbols.get((path, q), [])
                if matches:
                    return matches[0] if len(matches) == 1 else None
            return None

        for r in data["references"]:
            kind = EdgeType(r["kind"])
            src = unique(path, r["source"]) if r["source"] else module_ids[path]
            if not src:
                continue
            if kind == EdgeType.IMPORTS:
                mod, member = target_module(path, r["target"], lang)
                tgt = (unique(mod, member) if member else module_ids.get(mod)) if mod else None
            else:
                tgt = resolve(r["target"], r["source"])
            status = EC.STATICALLY_RESOLVED if tgt else EC.UNRESOLVED
            if not tgt:
                tgt = _id("semantic-boundary", path, r["target"])
                reason = "external_or_unresolved" if kind == EdgeType.IMPORTS or r["target"].split(".")[0] in aliases else "unresolved"
                if not node(tgt, NodeType.EXTERNAL_SERVICE, r["target"], path, r["line"],
                            {"kind": "boundary", "resolution": reason}, EC.UNRESOLVED):
                    continue
            edge(src, tgt, kind, path, r["line"], status, label=r["target"])
        for e in data["entries"]:
            src = resolve(e.get("handler", ""), e["symbol"]) if e.get("handler") else unique(path, e["symbol"])
            src = src or module_ids[path]
            eid = _id("semantic-entry", path, e["kind"], str(e["line"]), e["label"])
            status = EC.DIRECTLY_OBSERVED if e["resolution"] == "observed" else EC.DECLARED if e["resolution"] == "declared" else EC.UNRESOLVED if e["resolution"] == "unresolved" else EC.PROVIDER_INFERRED
            if node(eid, NodeType.ENDPOINT, e["label"], path, e["line"], e, status):
                edge(eid, src, EdgeType.HANDLES_ROUTE, path, e["line"], status)
                entries.append({"id": eid, "target_id": src, "path": path, **e})

    # Libraries often have no application entry point. Select bounded public callable roots
    # by visible outgoing calls, marking them inferred rather than runtime entry points.
    if not entries:
        counts = defaultdict(int)
        for ce in kg.edges:
            if ce.edge_type == EdgeType.CALLS:
                counts[ce.source_id] += 1
        public = [n for n in nodes.values() if n.properties.get("semantic_origin") == SCHEMA_VERSION
                  and n.node_type == NodeType.FUNCTION
                  and n.properties.get("kind") != "constructor" and not n.properties.get("name", "").startswith("_")
                  and counts[n.id]]
        for n in sorted(public, key=lambda n: (-counts[n.id], n.id))[:limits.max_flows]:
            path, line = n.properties["path"], n.properties["line_start"]
            eid = _id("semantic-entry", path, "public_api", n.id)
            e = {"kind": "public_api", "label": n.label, "line": line, "symbol": n.label,
                 "resolution": "inferred"}
            if node(eid, NodeType.ENDPOINT, n.label, path, line, e, EC.PROVIDER_INFERRED):
                edge(eid, n.id, EdgeType.REFERENCES, path, line, EC.PROVIDER_INFERRED)
                entries.append({"id": eid, "target_id": n.id, "path": path, **e})

    # Preserve inference provenance for architecture membership, based only on existing mappings.
    for e in list(kg.edges):
        if e.edge_type != EdgeType.IMPLEMENTS or e.properties.get("semantic_origin") == SCHEMA_VERSION:
            continue
        if e.target_id not in nodes or nodes[e.target_id].node_type != NodeType.COMPONENT:
            continue
        source_path = nodes[e.source_id].properties.get("path", "") if e.source_id in nodes else ""
        for path, mid in module_ids.items():
            if source_path and (path == source_path or path.startswith(source_path.rstrip("/") + "/")):
                edge(mid, e.target_id, EdgeType.IMPLEMENTS, path, 1, EC.PROVIDER_INFERRED, origin="architecture_mapping")

    # Bounded branching flow artifacts; repeated nodes and cycles do not expand twice.
    from networkx import MultiDiGraph
    call_graph = MultiDiGraph()
    for e in kg.edges:
        if e.edge_type == EdgeType.CALLS and e.properties.get("semantic_origin") == SCHEMA_VERSION:
            call_graph.add_edge(e.source_id, e.target_id, key=e.id, edge=e)
    flows = []
    for entry in entries[:limits.max_flows]:
        root = entry["target_id"]
        todo = deque([(root, 0)])
        seen = set()
        steps, links = [], []
        depth_truncated = False
        while todo and len(seen) < limits.max_flow_nodes:
            nid, depth = todo.popleft()
            if nid in seen:
                continue
            seen.add(nid)
            n = nodes[nid]
            steps.append({"id": nid, "label": n.label, "path": n.properties.get("path"), "line": n.properties.get("line_start"),
                          "boundary": n.properties.get("kind") == "boundary", "resolution": n.properties.get("resolution", "observed")})
            if depth >= limits.max_depth:
                depth_truncated |= nid in call_graph and bool(list(call_graph.successors(nid)))
                continue
            if nid not in call_graph:
                continue
            for _, tgt, attrs in list(call_graph.out_edges(nid, data=True))[:limits.max_flow_nodes]:
                ce = attrs["edge"]
                if len(links) >= limits.max_flow_nodes * 2:
                    break
                links.append({"source": nid, "target": tgt, "edge_id": ce.id, "resolution": ce.properties["resolution"],
                              "path": ce.properties["path"], "line": ce.properties["line"]})
                if tgt not in seen:
                    todo.append((tgt, depth + 1))
        flows.append({"id": _id("semantic-flow", entry["id"]), "entry": entry, "purpose": "Illustrate statically visible calls",
                      "kind": "static_approximation", "steps": steps, "links": [l for l in links if l["target"] in seen],
                      "truncated": depth_truncated or bool(todo) or any(x["source"] not in seen or x["target"] not in seen for x in links)})
    sem_edges = [e for e in kg.edges if e.properties.get("semantic_origin") == SCHEMA_VERSION]
    stats = {"schema_version": SCHEMA_VERSION, "commit_sha": kg.commit_sha, "files_discovered": discovered if discovered is not None else len(sources),
             "files_analyzed": len(parsed), "files_skipped": max(0, (discovered if discovered is not None else len(sources))-len(parsed)),
             "source_bytes": total, "symbols": sum(len(v) for v in symbols.values()), "relationships": len(sem_edges),
             "unresolved": sum(e.evidence_classification == EC.UNRESOLVED for e in sem_edges), "entry_points": len(entries),
             "cache_hits": hits, "cache_misses": misses, "seconds": round(time.monotonic()-start, 4),
             "truncation_reasons": {k: v for k, v in failures.items() if v}, "flows": flows,
             "limitations": ["Static approximations are not runtime traces; dynamic dispatch and shadowing may be unresolved.",
                             "GitDiagram relationships remain independent; absent static evidence is not a contradiction."]}
    kg.coverage.semantic = stats
    if any(failures.get(k) for k in ("graph_node_limit", "graph_edge_limit")):
        kg.coverage.graph_truncated = True
    return stats


def semantic_evidence_id(symbol_id: str, commit_sha: str) -> str:
    return _id("ev:sem", commit_sha, symbol_id)


def semantic_context(kg: KnowledgeGraph | None, query: str = "", limit: int = 12, allowed_ids: set[str] | None = None) -> dict:
    """Compact, deterministic source-backed symbol rank and call-neighborhood retrieval."""
    if kg is None or not kg.coverage.semantic:
        return {}
    words = query.lower().split()
    sem = [n for n in kg.nodes if n.properties.get("semantic_origin") == SCHEMA_VERSION
           and n.node_type in {NodeType.FUNCTION, NodeType.CLASS, NodeType.TYPE, NodeType.ENDPOINT}
           and (allowed_ids is None or semantic_evidence_id(n.id, kg.commit_sha) in allowed_ids)]
    degrees = defaultdict(int)
    for e in kg.edges:
        if e.edge_type == EdgeType.CALLS:
            degrees[e.source_id] += 1
            degrees[e.target_id] += 1
    ranked = sorted(sem, key=lambda n: (-sum(w in (n.label+" "+str(n.properties.get("path", ""))).lower() for w in words),
        n.node_type != NodeType.ENDPOINT, -degrees[n.id], n.id))[:limit]
    stats = kg.coverage.semantic
    return {"commit_sha": kg.commit_sha, "coverage": {k: v for k,v in stats.items() if k not in {"flows","seconds"}},
            "symbols": [{"id": n.id, "evidence_id": semantic_evidence_id(n.id, kg.commit_sha), "name": n.label, "path": n.properties.get("path"),
                         "line": n.properties.get("line_start"), "end_line": n.properties.get("line_end"),
                         "kind": n.properties.get("kind"), "signature": n.properties.get("signature", "")} for n in ranked],
            "flows": [{**flow, "steps": flow.get("steps", [])[:10],
                       "links": flow.get("links", [])[:12],
                       "truncated": flow.get("truncated", False) or len(flow.get("steps", [])) > 10 or len(flow.get("links", [])) > 12}
                      for flow in stats.get("flows", [])[:2]]}
