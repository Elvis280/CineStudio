/**
 * Offline Deterministic GitDiagram / Mermaid Flowchart Renderer & Mapper (Milestone 6).
 * - Sanitizes untrusted Mermaid source before parsing.
 * - Maps ArchitectureArtifact component IDs (comp:*) to Mermaid node IDs (node_*) explicitly.
 * - Extracts exact deterministic bounding boxes for camera zoom/pan, highlighting, and mascot pointing.
 * - Zero network access, zero eval/script execution, zero unsafe HTML injection.
 */

import { sanitizeMermaidSource, parseFlowchartGraph } from './mermaidSanitizer.js';
import { DESIGN_TOKENS } from '../design/designSystem.js';

function escapeXml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function slugify(str) {
  return String(str || '')
    .toLowerCase()
    .replace(/^comp:/, '')
    .replace(/^node_/, '')
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

/**
 * Explicitly map knowledge graph component IDs to rendered Mermaid node IDs.
 * Never assumes exact equality.
 */
export function mapComponentsToNodes(components = [], mermaidNodes = []) {
  const nodeById = new Map(mermaidNodes.map((n) => [n.id, n]));
  const nodeBySlug = new Map(mermaidNodes.map((n) => [slugify(n.id), n]));
  const nodeByLabel = new Map(mermaidNodes.map((n) => [slugify(n.label), n]));

  const mappings = [];
  const compToNode = {};
  const nodeToComp = {};
  const unmapped = [];

  for (const comp of components) {
    const cid = comp?.id;
    if (!cid) continue;
    let matched = null;
    let matchType = null;

    if (comp.mermaid_node_id && nodeById.has(comp.mermaid_node_id)) {
      matched = nodeById.get(comp.mermaid_node_id);
      matchType = 'explicit_mermaid_id';
    } else if (nodeById.has(cid)) {
      matched = nodeById.get(cid);
      matchType = 'exact_id';
    } else if (nodeBySlug.has(slugify(cid))) {
      matched = nodeBySlug.get(slugify(cid));
      matchType = 'slug_match';
    } else if (comp.name && nodeByLabel.has(slugify(comp.name))) {
      matched = nodeByLabel.get(slugify(comp.name));
      matchType = 'label_match';
    }

    if (matched) {
      compToNode[cid] = matched.id;
      nodeToComp[matched.id] = cid;
      mappings.push({
        componentId: cid,
        componentName: comp.name || cid,
        mermaidNodeId: matched.id,
        matchType,
        validated: true,
      });
    } else {
      unmapped.push(cid);
      mappings.push({
        componentId: cid,
        componentName: comp.name || cid,
        mermaidNodeId: null,
        matchType: 'unmapped',
        validated: false,
      });
    }
  }

  return { compToNode, nodeToComp, mappings, unmapped };
}

/**
 * Compute deterministic grid-grouped layout and bounding boxes for a parsed flowchart.
 * Works cleanly for both small (4-node) and large (21+ node GitDiagram) diagrams.
 */
export function layoutFlowchart(graph, { maxColsPerGroup = 3, nodeW = 240, nodeH = 74 } = {}) {
  const padX = 28;
  const padY = 48;
  const gapX = 28;
  const gapY = 26;
  const groupGapX = 48;
  const groupGapY = 44;

  const nodesById = new Map(graph.nodes.map((n) => [n.id, n]));
  const assigned = new Set();
  const groups = [];

  for (const sg of graph.subgraphs) {
    const members = sg.nodeIds.map((id) => nodesById.get(id)).filter(Boolean);
    members.forEach((m) => assigned.add(m.id));
    if (members.length) {
      groups.push({ id: sg.id, label: sg.label, nodes: members });
    }
  }
  const orphans = graph.nodes.filter((n) => !assigned.has(n.id));
  if (orphans.length) {
    groups.push({ id: 'group_other', label: 'Components', nodes: orphans });
  }

  // Place groups in a 2-column grid to keep aspect ratio close to 16:9
  const groupCols = groups.length > 2 ? 2 : Math.max(1, groups.length);
  const nodeBoxes = {};
  const groupBoxes = [];
  let rowY = 36;
  let totalW = 0;

  for (let i = 0; i < groups.length; i += groupCols) {
    const rowGroups = groups.slice(i, i + groupCols);
    let curX = 36;
    let maxRowH = 0;

    for (const g of rowGroups) {
      const cols = Math.min(maxColsPerGroup, Math.max(1, g.nodes.length));
      const rows = Math.ceil(g.nodes.length / cols);
      const gw = padX * 2 + cols * nodeW + (cols - 1) * gapX;
      const gh = padY + 26 + rows * nodeH + (rows - 1) * gapY;

      groupBoxes.push({ id: g.id, label: g.label, x: curX, y: rowY, width: gw, height: gh });

      g.nodes.forEach((node, idx) => {
        const c = idx % cols;
        const r = Math.floor(idx / cols);
        const nx = curX + padX + c * (nodeW + gapX);
        const ny = rowY + padY + r * (nodeH + gapY);
        nodeBoxes[node.id] = {
          id: node.id,
          label: node.label,
          subLabel: node.subLabel || '',
          groupId: g.id,
          x: nx,
          y: ny,
          width: nodeW,
          height: nodeH,
          cx: nx + nodeW / 2,
          cy: ny + nodeH / 2,
        };
      });

      curX += gw + groupGapX;
      maxRowH = Math.max(maxRowH, gh);
    }

    totalW = Math.max(totalW, curX - groupGapX + 36);
    rowY += maxRowH + groupGapY;
  }

  const totalH = Math.max(260, rowY - groupGapY + 36);
  return {
    width: Math.max(640, totalW),
    height: totalH,
    groupBoxes,
    nodeBoxes,
    edges: graph.edges,
  };
}

/**
 * Compute camera translate/scale to center a target node (and optional neighbors)
 * inside a target viewport rectangle without shrinking text into unreadability.
 */
export function computeCameraTransform(
  layout,
  targetNodeIds,
  viewport = { width: 1760, height: 690 },
  { padding = 120, maxScale = 1.65, minScale = 0.55 } = {}
) {
  const boxes = (targetNodeIds || []).map((id) => layout.nodeBoxes[id]).filter(Boolean);
  if (!boxes.length) {
    const sx = viewport.width / layout.width;
    const sy = viewport.height / layout.height;
    const scale = Math.max(minScale, Math.min(1.0, Math.min(sx, sy)));
    return { scale: Number(scale.toFixed(3)), tx: 0, ty: 0, focusBox: null };
  }

  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const b of boxes) {
    minX = Math.min(minX, b.x);
    minY = Math.min(minY, b.y);
    maxX = Math.max(maxX, b.x + b.width);
    maxY = Math.max(maxY, b.y + b.height);
  }
  const fw = Math.max(120, maxX - minX + padding * 2);
  const fh = Math.max(90, maxY - minY + padding * 2);
  const rawScale = Math.min(viewport.width / fw, viewport.height / fh);
  const scale = Math.max(minScale, Math.min(maxScale, rawScale));
  const fcx = (minX + maxX) / 2;
  const fcy = (minY + maxY) / 2;
  const tx = viewport.width / 2 - fcx * scale;
  const ty = viewport.height / 2 - fcy * scale;

  return {
    scale: Number(scale.toFixed(3)),
    tx: Number(tx.toFixed(1)),
    ty: Number(ty.toFixed(1)),
    focusBox: { x: minX, y: minY, width: maxX - minX, height: maxY - minY },
  };
}

/**
 * Render an ArchitectureArtifact's Mermaid source into a clean, sanitized inline SVG
 * plus component mappings and exact bounding boxes.
 */
export function renderArchitectureDiagram(artifact, { highlightComponentIds = [], dimUnrelated = false, idPrefix = 'diag' } = {}) {
  const { sanitized, warnings, removedLines } = sanitizeMermaidSource(artifact?.mermaid_source || '');
  const graph = parseFlowchartGraph(sanitized);
  const isFallback = graph.nodes.length === 0;

  let activeGraph = graph;
  if (isFallback) {
    // Explicit metadata fallback when Mermaid source is empty or unparseable
    const comps = artifact?.components || [];
    activeGraph = {
      direction: 'TD',
      subgraphs: [{ id: 'group_meta', label: 'Validated Architecture Metadata', nodeIds: comps.slice(0, 12).map((c) => c.id) }],
      nodes: comps.slice(0, 12).map((c) => ({ id: c.id, label: c.name || c.id, subLabel: c.group || '', groupId: 'group_meta' })),
      edges: [],
    };
  }

  const mapping = mapComponentsToNodes(artifact?.components || [], activeGraph.nodes);
  const layout = layoutFlowchart(activeGraph);

  const highlightNodes = new Set(
    highlightComponentIds.map((cid) => mapping.compToNode[cid] || cid)
  );
  const hasHighlight = highlightNodes.size > 0;
  const { colors } = DESIGN_TOKENS;

  const edgeSvgs = layout.edges
    .map((e, idx) => {
      const a = layout.nodeBoxes[e.from];
      const b = layout.nodeBoxes[e.to];
      if (!a || !b) return '';
      const active = hasHighlight && (highlightNodes.has(e.from) || highlightNodes.has(e.to));
      const stroke = active ? colors.amber : colors.teal;
      const opacity = hasHighlight && dimUnrelated && !active ? 0.2 : 0.78;
      const width = active ? 4.5 : 2.6;
      const mx = (a.cx + b.cx) / 2;
      const my = (a.cy + b.cy) / 2 - 14;
      const pathD = `M ${a.cx} ${a.cy} Q ${mx} ${my} ${b.cx} ${b.cy}`;
      return `<path id="${idPrefix}-edge-${idx}" data-from="${escapeXml(e.from)}" data-to="${escapeXml(e.to)}" d="${pathD}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" opacity="${opacity}" marker-end="url(#${idPrefix}-arrow)" />`;
    })
    .join('\n');

  const groupSvgs = layout.groupBoxes
    .map(
      (g) => `<g id="${idPrefix}-group-${escapeXml(g.id)}" data-group-id="${escapeXml(g.id)}">
  <rect x="${g.x}" y="${g.y}" width="${g.width}" height="${g.height}" rx="18" fill="${colors.surfaceMuted}" stroke="${colors.ink}" stroke-width="3" stroke-dasharray="10 6" opacity="0.88" />
  <text x="${g.x + 20}" y="${g.y + 30}" font-family="Nunito, Segoe UI, sans-serif" font-size="18" font-weight="800" fill="${colors.teal}">${escapeXml(g.label)}</text>
</g>`
    )
    .join('\n');

  const nodeSvgs = Object.values(layout.nodeBoxes)
    .map((n) => {
      const compId = mapping.nodeToComp[n.id] || '';
      const isHi = highlightNodes.has(n.id);
      const dimmed = hasHighlight && dimUnrelated && !isHi;
      const fill = isHi ? colors.amberSoft : colors.surface;
      const stroke = isHi ? colors.amber : colors.ink;
      const sw = isHi ? 5 : 3.2;
      const label = n.label.length > 26 ? `${n.label.slice(0, 24)}…` : n.label;
      const sub = n.subLabel.length > 28 ? `${n.subLabel.slice(0, 26)}…` : n.subLabel;
      return `<g id="${idPrefix}-node-${escapeXml(n.id)}" data-mermaid-id="${escapeXml(n.id)}" data-component-id="${escapeXml(compId)}" opacity="${dimmed ? 0.3 : 1}">
  <rect x="${n.x}" y="${n.y}" width="${n.width}" height="${n.height}" rx="14" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" />
  <text x="${n.cx}" y="${n.y + (sub ? 33 : 43)}" text-anchor="middle" font-family="Nunito, Segoe UI, sans-serif" font-size="17" font-weight="800" fill="${colors.ink}">${escapeXml(label)}</text>
  ${sub ? `<text x="${n.cx}" y="${n.y + 56}" text-anchor="middle" font-family="Consolas, monospace" font-size="13" font-weight="600" fill="${colors.inkMuted}">${escapeXml(sub)}</text>` : ''}
</g>`;
    })
    .join('\n');

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" id="${idPrefix}-svg" viewBox="0 0 ${layout.width} ${layout.height}" width="${layout.width}" height="${layout.height}" data-version-status="${escapeXml(artifact?.version_status || 'unknown')}" data-is-fallback="${isFallback}">
  <defs>
    <marker id="${idPrefix}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="${colors.teal}" />
    </marker>
  </defs>
  ${groupSvgs}
  ${edgeSvgs}
  ${nodeSvgs}
</svg>`;

  return {
    svg,
    layout,
    mapping,
    sanitization: { removedLines, warnings },
    isFallback,
    versionStatus: artifact?.version_status || 'unknown',
    isLargeDiagram: activeGraph.nodes.length > 10,
  };
}
