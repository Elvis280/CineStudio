"""Safe, deterministic parser for GitDiagram Markdown and Mermaid flowcharts."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from backend.models.architecture import (
    ArchitectureComponent,
    ArchitectureConnection,
    SourceReference,
)

_MERMAID_BLOCK_RE = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_LAST_UPDATED_RE = re.compile(r"last updated\s+([0-9]{4}-[0-9]{2}-[0-9]{2})", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_BLOCK_RE = re.compile(r"<script[^>]*>.*?</script>", re.DOTALL | re.IGNORECASE)
_CLICK_DIRECTIVE_RE = re.compile(r"^\s*click\s+", re.IGNORECASE)

# Matches Mermaid node declarations like: node_id["Label<br/>[src/app.py]"]
_MERMAID_NODE_RE = re.compile(
    r'^\s*([A-Za-z0-9_.-]+)\s*\[\s*(?:"([^"]+)"|([^"\]]+?))\s*\]\s*$'
)
# Matches Mermaid edges like: A -->|"label"| B  or  A["Label [path]"] --> B["Label [path]"]
_MERMAID_EDGE_RE = re.compile(
    r'^\s*([A-Za-z0-9_.-]+)(?:\s*\[\s*(?:"([^"]+)"|([^"\]]+?))\s*\])?\s*'
    r'(?:--+>|-\.+->|==+>)(?:\s*\|\s*"?([^"|]+?)"?\s*\|)?\s*'
    r'([A-Za-z0-9_.-]+)(?:\s*\[\s*(?:"([^"]+)"|([^"\]]+?))\s*\])?\s*$'
)
_SUBGRAPH_START_RE = re.compile(
    r'^\s*subgraph\s+([A-Za-z0-9_.-]+)(?:\s*\[\s*"?([^"\]]+?)"?\s*\])?',
    re.IGNORECASE,
)
_SUBGRAPH_END_RE = re.compile(r"^\s*end\s*$", re.IGNORECASE)
_BRACKET_PATHS_RE = re.compile(r"\[([^\]]+)\]")
_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_ARROW_CONN_RE = re.compile(r"^(.+?)\s*(?:->|→)\s*(.+?)(?::\s*(.+))?$")


@dataclass
class ParsedArchitecture:
    """Intermediate parsed output from Markdown or Mermaid text."""

    explanation: str | None = None
    mermaid_source: str | None = None
    provider_updated_at: str | None = None
    components: list[ArchitectureComponent] = field(default_factory=list)
    connections: list[ArchitectureConnection] = field(default_factory=list)
    source_references: list[SourceReference] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


def sanitize_untrusted_mermaid(mermaid_source: str) -> tuple[str, list[str]]:
    """Strip unsafe script tags and click directives from untrusted Mermaid source."""
    limitations: list[str] = []
    cleaned = _SCRIPT_BLOCK_RE.sub("", mermaid_source)
    if cleaned != mermaid_source:
        limitations.append("Removed <script> block from untrusted Mermaid source.")

    safe_lines: list[str] = []
    removed_clicks = 0
    for line in cleaned.splitlines():
        if _CLICK_DIRECTIVE_RE.match(line):
            removed_clicks += 1
            continue
        safe_lines.append(line)

    if removed_clicks > 0:
        limitations.append(
            f"Ignored {removed_clicks} Mermaid click directive(s) as untrusted input."
        )

    return "\n".join(safe_lines).strip(), limitations


def make_stable_component_id(name: str, mermaid_node_id: str | None = None) -> str:
    """Generate a deterministic slug ID for an architecture component."""
    base = mermaid_node_id or name
    slug = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")
    if not slug:
        slug = hashlib.sha1(base.encode("utf-8")).hexdigest()[:10]
    return f"comp:{slug[:64]}"


def make_stable_connection_id(source_id: str, target_id: str, label: str | None = None) -> str:
    raw = f"{source_id}|{target_id}|{(label or '').strip().lower()}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"conn:{digest}"


def _clean_text(text: str) -> str:
    without_br = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
    without_tags = _HTML_TAG_RE.sub("", without_br)
    return re.sub(r"\s+", " ", without_tags).strip()


def _extract_paths_from_text(text: str) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for match in _CODE_SPAN_RE.findall(text):
        candidate = match.strip().replace("\\", "/")
        if _looks_like_repo_path(candidate) and candidate not in seen:
            seen.add(candidate)
            paths.append(candidate)
    for match in _BRACKET_PATHS_RE.findall(text):
        for part in re.split(r"[,;]", match):
            candidate = part.strip().replace("\\", "/")
            if _looks_like_repo_path(candidate) and candidate not in seen:
                seen.add(candidate)
                paths.append(candidate)
    return paths


def _looks_like_repo_path(value: str) -> bool:
    if not value or len(value) > 260:
        return False
    if value.startswith(("http://", "https://", "/")):
        return False
    if any(ch in value for ch in (" ", "<", ">", "{", "}", "|", '"', "'")):
        return False
    return "/" in value or bool(re.match(r"^[A-Za-z0-9_.-]+\.[A-Za-z0-9]+$", value))


def parse_gitdiagram_markdown(
    markdown_text: str,
    *,
    fallback_mermaid: str | None = None,
) -> ParsedArchitecture:
    """Parse structured Markdown from GitDiagram's MCP tool or .md endpoint."""
    result = ParsedArchitecture()

    updated_match = _LAST_UPDATED_RE.search(markdown_text)
    if updated_match:
        result.provider_updated_at = updated_match.group(1)

    # Extract mermaid code block (prefer fenced block, else fallback)
    mermaid_match = _MERMAID_BLOCK_RE.search(markdown_text)
    raw_mermaid = mermaid_match.group(1) if mermaid_match else fallback_mermaid
    if raw_mermaid:
        safe_mermaid, mermaid_notes = sanitize_untrusted_mermaid(raw_mermaid)
        result.mermaid_source = safe_mermaid
        result.limitations.extend(mermaid_notes)

    # Split Markdown into level-2 sections
    sections: dict[str, str] = {}
    current_heading = "_preamble"
    buffer: list[str] = []
    for line in markdown_text.splitlines():
        if line.startswith("## "):
            sections[current_heading] = "\n".join(buffer).strip()
            heading_text = line[3:].strip().lower()
            current_heading = re.sub(r"\s*\(\d+\)\s*$", "", heading_text).strip()
            buffer = []
        else:
            buffer.append(line)
    sections[current_heading] = "\n".join(buffer).strip()

    explanation = sections.get("explanation") or sections.get("overview")
    if explanation:
        result.explanation = _clean_text(explanation)

    # Parse components section if present (GitDiagram MCP format)
    components_text = sections.get("components")
    comp_by_name: dict[str, ArchitectureComponent] = {}
    if components_text:
        current_group: str | None = None
        for line in components_text.splitlines():
            stripped = line.strip()
            if stripped.startswith("### "):
                current_group = stripped[4:].strip()
                continue
            if not stripped.startswith(("- ", "* ")):
                continue
            item = stripped[2:].strip()
            # Format: **Component Name** (`path/a`, `path/b`): description
            bold_match = re.match(r"\*\*([^*]+)\*\*\s*(.*)", item)
            if not bold_match:
                continue
            name = _clean_text(bold_match.group(1))
            rest = bold_match.group(2).strip()
            paths = _extract_paths_from_text(rest)
            desc = rest
            if ":" in rest:
                _, after_colon = rest.split(":", 1)
                desc = _clean_text(after_colon)
            else:
                desc = _clean_text(rest)

            comp_id = make_stable_component_id(name)
            refs = [SourceReference(path=p, validated=False, match_type="unverified") for p in paths]
            comp = ArchitectureComponent(
                id=comp_id,
                name=name,
                group=current_group,
                description=desc or None,
                source_references=refs,
            )
            result.components.append(comp)
            comp_by_name[name.lower()] = comp

    # Parse connections section if present
    connections_text = sections.get("connections")
    if connections_text:
        for line in connections_text.splitlines():
            stripped = line.strip()
            if not stripped.startswith(("- ", "* ")):
                continue
            item = _clean_text(stripped[2:].replace("**", ""))
            arrow_match = _ARROW_CONN_RE.match(item)
            if not arrow_match:
                continue
            src_name = arrow_match.group(1).strip()
            tgt_name = arrow_match.group(2).strip()
            label = arrow_match.group(3).strip() if arrow_match.group(3) else None

            src_comp = comp_by_name.get(src_name.lower())
            tgt_comp = comp_by_name.get(tgt_name.lower())
            src_id = src_comp.id if src_comp else make_stable_component_id(src_name)
            tgt_id = tgt_comp.id if tgt_comp else make_stable_component_id(tgt_name)

            result.connections.append(
                ArchitectureConnection(
                    id=make_stable_connection_id(src_id, tgt_id, label),
                    source_component_id=src_id,
                    target_component_id=tgt_id,
                    label=label,
                )
            )

    # Supplement or populate from Mermaid flowchart when Markdown lacked structured sections
    if result.mermaid_source:
        mermaid_parsed = parse_mermaid_flowchart(result.mermaid_source)
        if not result.components:
            result.components = mermaid_parsed.components
        if not result.connections:
            result.connections = mermaid_parsed.connections

    # Collect unique artifact-level source references
    seen_paths: set[str] = set()
    for comp in result.components:
        for ref in comp.source_references:
            if ref.path not in seen_paths:
                seen_paths.add(ref.path)
                result.source_references.append(ref.model_copy())

    return result


def parse_mermaid_flowchart(mermaid_source: str) -> ParsedArchitecture:
    """Extract components, groups, source path hints, and edges from a Mermaid flowchart."""
    safe_source, limitations = sanitize_untrusted_mermaid(mermaid_source)
    result = ParsedArchitecture(mermaid_source=safe_source, limitations=limitations)

    group_stack: list[str] = []
    node_map: dict[str, ArchitectureComponent] = {}

    for raw_line in safe_source.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("%%", "flowchart ", "graph ", "classDef ", "class ", "style ", "linkStyle ")):
            continue

        sg_match = _SUBGRAPH_START_RE.match(line)
        if sg_match:
            sg_label = sg_match.group(2) or sg_match.group(1)
            group_stack.append(_clean_text(sg_label))
            continue

        if _SUBGRAPH_END_RE.match(line):
            if group_stack:
                group_stack.pop()
            continue

        edge_match = _MERMAID_EDGE_RE.match(line)
        if edge_match:
            src_node_id = edge_match.group(1)
            src_inline_label = edge_match.group(2) or edge_match.group(3)
            edge_label = edge_match.group(4)
            tgt_node_id = edge_match.group(5)
            tgt_inline_label = edge_match.group(6) or edge_match.group(7)
            current_group = group_stack[-1] if group_stack else None

            def _ensure_inline(nid: str, inline_label: str | None) -> ArchitectureComponent | None:
                if nid in node_map:
                    return node_map[nid]
                if inline_label:
                    paths = _extract_paths_from_text(inline_label)
                    display_label = _clean_text(_BRACKET_PATHS_RE.sub("", inline_label)) or nid
                    comp = ArchitectureComponent(
                        id=make_stable_component_id(display_label, nid),
                        name=display_label,
                        group=current_group,
                        source_references=[
                            SourceReference(path=p, validated=False, match_type="unverified") for p in paths
                        ],
                        mermaid_node_id=nid,
                    )
                    node_map[nid] = comp
                    result.components.append(comp)
                    return comp
                return None

            src_comp = _ensure_inline(src_node_id, src_inline_label)
            tgt_comp = _ensure_inline(tgt_node_id, tgt_inline_label)
            src_id = src_comp.id if src_comp else make_stable_component_id(src_node_id, src_node_id)
            tgt_id = tgt_comp.id if tgt_comp else make_stable_component_id(tgt_node_id, tgt_node_id)
            clean_label = _clean_text(edge_label) if edge_label else None
            result.connections.append(
                ArchitectureConnection(
                    id=make_stable_connection_id(src_id, tgt_id, clean_label),
                    source_component_id=src_id,
                    target_component_id=tgt_id,
                    label=clean_label,
                )
            )
            continue

        node_match = _MERMAID_NODE_RE.match(line)
        if node_match:
            node_id = node_match.group(1)
            raw_label = node_match.group(2) or node_match.group(3) or node_id
            paths = _extract_paths_from_text(raw_label)
            display_label = _clean_text(_BRACKET_PATHS_RE.sub("", raw_label)) or node_id
            comp = ArchitectureComponent(
                id=make_stable_component_id(display_label, node_id),
                name=display_label,
                group=group_stack[-1] if group_stack else None,
                source_references=[
                    SourceReference(path=p, validated=False, match_type="unverified") for p in paths
                ],
                mermaid_node_id=node_id,
            )
            node_map[node_id] = comp
            result.components.append(comp)

    seen_paths: set[str] = set()
    for comp in result.components:
        for ref in comp.source_references:
            if ref.path not in seen_paths:
                seen_paths.add(ref.path)
                result.source_references.append(ref.model_copy())

    return result
