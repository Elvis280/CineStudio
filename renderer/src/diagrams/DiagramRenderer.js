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
export function layoutFlowchart(graph, { maxColsPerGroup = 4, nodeW = 258, nodeH = 104, targetAspect=2.52 } = {}) {
  const padX=26,padY=52,gapX=36,gapY=34,groupGapX=64,groupGapY=44,margin=20;
  const nodesById=new Map(graph.nodes.map(n=>[n.id,n]));
  const assigned=new Set(),groups=[];
  for(const sg of graph.subgraphs){
    const members=sg.nodeIds.map(id=>nodesById.get(id)).filter(Boolean);
    members.forEach(n=>assigned.add(n.id));
    if(members.length)groups.push({id:sg.id,label:sg.label,nodes:members});
  }
  const orphans=graph.nodes.filter(n=>!assigned.has(n.id));
  const entry=orphans.length?{id:'group_other',label:'Outside the groups',nodes:orphans}:null;
  // Choose group grid and internal columns by how well the resulting geometry
  // fills a wide video viewport. Put the external actor at the top, not at
  // the bottom of an unbalanced wide strip.
  function dimensions(g,nodeCols){
    const cols=Math.min(nodeCols,g.nodes.length),rows=Math.ceil(g.nodes.length/cols);
    return {g,cols,w:2*padX+cols*nodeW+(cols-1)*gapX,h:padY+22+rows*nodeH+(rows-1)*gapY};
  }
  function candidate(groupCols,nodeCols){
    const rows=[];
    if(entry)rows.push([dimensions(entry,Math.min(maxColsPerGroup,3))]);
    for(let i=0;i<groups.length;i+=groupCols)rows.push(groups.slice(i,i+groupCols).map(g=>dimensions(g,nodeCols)));
    if(!rows.length)return null;
    const widths=rows.map(row=>row.reduce((a,b)=>a+b.w,0)+groupGapX*Math.max(0,row.length-1));
    const width=Math.max(...widths)+2*margin;
    const height=rows.reduce((a,row)=>a+Math.max(...row.map(x=>x.h)),0)+groupGapY*(rows.length-1)+2*margin;
    const fit=Math.min(targetAspect/width,1/height);
    const fill=(width*fit/targetAspect)*(height*fit);
    return {rows,width,height,widths,score:fit*(.76+.24*fill)};
  }
  let best=null;
  for(let gc=1;gc<=Math.min(4,Math.max(1,groups.length));gc++)
    for(let nc=1;nc<=maxColsPerGroup;nc++){const c=candidate(gc,nc);if(c&&(!best||c.score>best.score))best=c;}
  const nodeBoxes={},groupBoxes=[];
  if(!best)return {width:640,height:260,groupBoxes,nodeBoxes,edges:graph.edges};
  let y=margin;
  best.rows.forEach((row,ri)=>{
    let x=(best.width-best.widths[ri])/2;
    const rh=Math.max(...row.map(g=>g.h));
    for(const {g,cols,w,h} of row){
      groupBoxes.push({id:g.id,label:g.label,x,y,width:w,height:h});
      g.nodes.forEach((n,i)=>{
        const r=Math.floor(i/cols),c=i%cols,nInRow=Math.min(cols,g.nodes.length-r*cols);
        const nx=x+padX+c*(nodeW+gapX)+(cols-nInRow)*(nodeW+gapX)/2,ny=y+padY+r*(nodeH+gapY);
        nodeBoxes[n.id]={id:n.id,label:n.label,subLabel:n.subLabel||'',groupId:g.id,x:nx,y:ny,width:nodeW,height:nodeH,cx:nx+nodeW/2,cy:ny+nodeH/2};
      });
      x+=w+groupGapX;
    }
    y+=rh+groupGapY;
  });
  return {width:best.width,height:best.height,groupBoxes,nodeBoxes,edges:graph.edges};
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
    const scale = Math.max(0.1, Math.min(sx, sy)*.97);
    return { scale: Number(scale.toFixed(3)), tx: Number(((viewport.width-layout.width*scale)/2).toFixed(1)), ty: Number(((viewport.height-layout.height*scale)/2).toFixed(1)), focusBox: null };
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
  const scale = Math.min(maxScale, rawScale); // never crop the requested nodes to enforce a minimum zoom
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
export function renderArchitectureDiagram(artifact, { highlightComponentIds = [], dimUnrelated = false, idPrefix = 'diag', showEdgeLabels = false } = {}) {
  const { sanitized, warnings, removedLines } = sanitizeMermaidSource(artifact?.mermaid_source || '');
  const graph = parseFlowchartGraph(sanitized);
  const initialMapping = mapComponentsToNodes(artifact?.components || [], graph.nodes);
  const isFallback = graph.nodes.length === 0 || initialMapping.unmapped.length > 0;

  let activeGraph = graph;
  if (isFallback) {
    // Preserve the provider's normalized groups/connections when a raw Mermaid
    // construct is unrecognized. No invented edges and no executable HTML.
    const comps = artifact?.components || [];
    const ids = new Map(comps.map((c,i)=>[c.id,/^[A-Za-z0-9_:-]+$/.test(c.mermaid_node_id||'')?c.mermaid_node_id:'meta_'+i]));
    const groups = new Map();
    const nodes = comps.map((c,i)=>{
      const label=c.group||'Components';
      if(!groups.has(label))groups.set(label,{id:'group_meta_'+groups.size,label,nodeIds:[]});
      const group=groups.get(label),id=ids.get(c.id);
      group.nodeIds.push(id);
      return {id,label:c.name||c.id,subLabel:c.source_references?.[0]?.path||'',groupId:group.id};
    });
    activeGraph = {
      direction:'LR', subgraphs:[...groups.values()], nodes,
      edges:(artifact?.connections||[]).filter(e=>ids.has(e.source_component_id)&&ids.has(e.target_component_id))
        .map(e=>({from:ids.get(e.source_component_id),to:ids.get(e.target_component_id),label:e.label||''})),
    };
  }

  const normalizedComps = isFallback ? (artifact?.components || []).map((c,i)=>({...c,mermaid_node_id:activeGraph.nodes[i]?.id})) : (artifact?.components || []);
  const mapping = mapComponentsToNodes(normalizedComps, activeGraph.nodes);
  const layout = layoutFlowchart(activeGraph);

  const highlightNodes = new Set(
    highlightComponentIds.map((cid) => mapping.compToNode[cid] || cid)
  );
  const hasHighlight = highlightNodes.size > 0;
  const { colors } = DESIGN_TOKENS;

  const edgePaths=[];
  const edgeSvgs = layout.edges
    .map((e, idx) => {
      const a = layout.nodeBoxes[e.from];
      const b = layout.nodeBoxes[e.to];
      if (!a || !b) return '';
      const active = hasHighlight && (highlightNodes.has(e.from) || highlightNodes.has(e.to));
      const stroke = active ? colors.amber : colors.teal;
      const opacity = hasHighlight && dimUnrelated && !active ? 0.2 : 0.78;
      const width = active ? 4.5 : 2.6;
      const dx=b.cx-a.cx,dy=b.cy-a.cy;
      // Attach curved connectors outside the rounded rectangle, not the
      // old ellipse. Clamp near corners to preserve a clean visible arrowhead.
      const anchor=(n,vx,vy)=>{
        const hw=n.width/2,hh=n.height/2,r=18;
        const clamp=(v,limit)=>Math.max(-limit,Math.min(limit,v));
        if(Math.abs(vx)/hw>=Math.abs(vy)/hh){
          return {x:n.cx+(Math.sign(vx)||1)*(hw+4),
                  y:n.cy+clamp(vy*hw/Math.max(1,Math.abs(vx)),hh-r)};
        }
        return {x:n.cx+clamp(vx*hh/Math.max(1,Math.abs(vy)),hw-r),
                y:n.cy+(Math.sign(vy)||1)*(hh+4)};
      };
      const start=anchor(a,dx,dy),end=anchor(b,-dx,-dy);
      const mx=(start.x+end.x)/2-dy*.13+(idx%3-1)*12,my=(start.y+end.y)/2+dx*.13-(idx%3-1)*12;
      const pathD = `M ${start.x} ${start.y} Q ${mx} ${my} ${end.x} ${end.y}`;
      edgePaths[idx]={from:e.from,to:e.to,start,control:{x:mx,y:my},end};
      return `<path id="${idPrefix}-edge-${idx}" data-from="${escapeXml(e.from)}" data-to="${escapeXml(e.to)}" d="${pathD}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" opacity="${opacity}" marker-end="url(#${idPrefix}-arrow)" /><circle id="${idPrefix}-pulse-${idx}" cx="0" cy="0" r="9" fill="#d97706" stroke="#fffdf5" stroke-width="3" opacity="0"/>`;
    })
    .join('\n');

  const edgeLabels = showEdgeLabels ? layout.edges.map((e, idx) => {
    const p = edgePaths[idx];
    if (!p || !e.label) return '';
    const x = (p.start.x + 2*p.control.x + p.end.x)/4;
    const y = (p.start.y + 2*p.control.y + p.end.y)/4;
    return `<text x="${x}" y="${y-7}" font-family="Segoe UI, sans-serif" font-size="14" text-anchor="middle" font-weight="700" fill="${colors.teal}" stroke="#fffdf5" stroke-width="4" paint-order="stroke">${escapeXml(e.label)}</text>`;
  }).join('') : '';

  const groupSvgs = layout.groupBoxes
    .map(
      (g) => `<g id="${idPrefix}-group-${escapeXml(g.id)}" data-group-id="${escapeXml(g.id)}">
  <rect x="${g.x}" y="${g.y}" width="${g.width}" height="${g.height}" rx="28" fill="${colors.tealSoft}" fill-opacity=".24" stroke="${colors.teal}" stroke-width="2" stroke-dasharray="8 7" stroke-opacity=".85" />
  <text x="${g.x + 20}" y="${g.y + 30}" font-family="Nunito, Segoe UI, sans-serif" font-size="22" font-weight="800" fill="${colors.teal}">${escapeXml(g.label)}</text>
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
  <rect class="rs-arch-node-shape" x="${n.x}" y="${n.y}" width="${n.width}" height="${n.height}" rx="18" ry="18" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" />
  <text x="${n.cx}" y="${n.y + (sub ? 43 : 58)}" text-anchor="middle" font-family="Nunito, Segoe UI, sans-serif" font-size="${label.length>22?18:22}" font-weight="800" fill="${colors.ink}">${escapeXml(label)}</text>
  ${sub ? `<text x="${n.cx}" y="${n.y + 70}" text-anchor="middle" font-family="Consolas, monospace" font-size="16" font-weight="600" fill="${colors.inkMuted}">${escapeXml(sub)}</text>` : ''}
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
  ${edgeLabels}
  ${nodeSvgs}
</svg>`;

  return {
    svg,
    layout,
    edgePaths,
    mapping,
    sanitization: { removedLines, warnings },
    isFallback,
    versionStatus: artifact?.version_status || 'unknown',
    isLargeDiagram: activeGraph.nodes.length > 10,
  };
}
