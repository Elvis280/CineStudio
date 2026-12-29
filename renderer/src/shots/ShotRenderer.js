/**
 * Dynamic Shot-Based Visual Composition Renderer.
 *
 * Interprets validated structured JSON shots into real SVG objects, branching
 * directed graphs, animated forward/backward edge pulses, live value updates,
 * synchronized code highlights, equations, and deterministic camera transforms.
 *
 * Security: Escapes all text strictly; never executes LLM-generated HTML/JS/SVG.
 * Determinism: Zero wall-clock timers, zero Math.random(); 100% seekable GSAP timeline.
 */

import { DESIGN_TOKENS } from '../design/designSystem.js';
import { escapeHtml, highlightCodeLine } from '../templates/SceneTemplateRegistry.js';
import { sketchUnderlinePath } from '../animations/sketchDraw.js';

export const SUPPORTED_SHOT_LAYOUTS = Object.freeze([
  'full_graph',
  'code_with_graph',
  'full_code',
  'centered_equation',
  'comparison',
  'hero_demo',
  'split_demo',
  'tech_grid',
  'screenshot_closeup',
]);

export const SUPPORTED_SHOT_ACTIONS = Object.freeze([
  'reveal', 'draw', 'hide', 'move', 'highlight', 'dim',
  'update_value', 'trace_edge', 'reverse_trace',
  'reveal_equation_term', 'highlight_code_lines',
  'zoom_to', 'pan_to', 'point_at', 'gesture', 'transition',
]);

const ROLE_COLORS = Object.freeze({
  neutral: { fill: '#fffdf5', stroke: '#1e2022', badge: '#e8f1f2', text: '#1a535c' },
  input:   { fill: '#e6f4f1', stroke: '#1a535c', badge: '#1a535c', text: '#ffffff' },
  op:      { fill: '#fff8e1', stroke: '#b45309', badge: '#fef3c7', text: '#92400e' },
  output:  { fill: '#fef3c7', stroke: '#d97706', badge: '#b45309', text: '#ffffff' },
  accent:  { fill: '#e0f2fe', stroke: '#0369a1', badge: '#bae6fd', text: '#0c4a6e' },
  danger:  { fill: '#fee2e2', stroke: '#b91c1c', badge: '#fecaca', text: '#991b1b' },
  success: { fill: '#dcfce7', stroke: '#15803d', badge: '#bbf7d0', text: '#166534' },
});

/**
 * Deterministic layered DAG layout preserving branching/merging topology.
 * Respects normalized x/y hints (0..1) when supplied by the visual director.
 */
export function layoutDirectedGraph(nodes, edges, viewport = { x: 0, y: 0, width: 1760, height: 680 }) {
  const padX = 130;
  const padY = 105;
  const usableW = Math.max(200, viewport.width - padX * 2);
  const usableH = Math.max(180, viewport.height - padY * 2);

  const byId = new Map();
  nodes.forEach((n) => byId.set(n.id, n));

  // Topological depth assignment (handles arbitrary branching & merging cleanly)
  const inDeg = new Map();
  const children = new Map();
  nodes.forEach((n) => {
    inDeg.set(n.id, 0);
    children.set(n.id, []);
  });
  edges.forEach((e) => {
    if (byId.has(e.from_id) && byId.has(e.to_id)) {
      inDeg.set(e.to_id, (inDeg.get(e.to_id) || 0) + 1);
      children.get(e.from_id).push(e.to_id);
    }
  });

  const depth = new Map();
  const queue = [];
  nodes.forEach((n) => {
    if ((inDeg.get(n.id) || 0) === 0) {
      depth.set(n.id, 0);
      queue.push(n.id);
    }
  });
  let guard = 0;
  while (queue.length && guard < nodes.length * 4 + 20) {
    guard += 1;
    const u = queue.shift();
    const du = depth.get(u) || 0;
    for (const v of children.get(u) || []) {
      const nextD = Math.max(depth.get(v) || 0, du + 1);
      depth.set(v, nextD);
      inDeg.set(v, Math.max(0, (inDeg.get(v) || 1) - 1));
      if (inDeg.get(v) === 0) queue.push(v);
    }
  }
  nodes.forEach((n, idx) => {
    if (!depth.has(n.id)) depth.set(n.id, idx % 3);
  });

  const layers = new Map();
  let maxLayer = 0;
  nodes.forEach((n) => {
    const d = depth.get(n.id) || 0;
    maxLayer = Math.max(maxLayer, d);
    if (!layers.has(d)) layers.set(d, []);
    layers.get(d).push(n);
  });

  const positioned = new Map();
  // Detect whether supplied x/y hints would collide (too close for node boxes)
  let hintsCollide = false;
  const rawPts = nodes.map((n) => {
    const d = depth.get(n.id) || 0;
    const group = layers.get(d) || [n];
    const rowIdx = group.indexOf(n);
    const autoX = maxLayer === 0 ? 0.5 : d / maxLayer;
    const autoY = group.length === 1 ? 0.5 : (rowIdx + 0.5) / group.length;
    const hasHintX = Number.isFinite(Number(n.x)) && n.x !== null;
    const hasHintY = Number.isFinite(Number(n.y)) && n.y !== null;
    const nx = hasHintX ? Number(n.x) : autoX;
    const ny = hasHintY ? Number(n.y) : autoY;
    const isOp = n.node_kind === 'op';
    const w = isOp ? 96 : Math.min(200, Math.max(150, Math.floor(usableW / Math.max(2, maxLayer + 1) - 48)));
    const h = isOp ? 96 : 112;
    return {
      n,
      autoX,
      autoY,
      hasHint: hasHintX || hasHintY,
      cx: viewport.x + padX + nx * usableW,
      cy: viewport.y + padY + ny * usableH,
      w,
      h,
    };
  });

  for (let i = 0; i < rawPts.length; i++) {
    for (let j = i + 1; j < rawPts.length; j++) {
      const a = rawPts[i];
      const b = rawPts[j];
      if ((a.hasHint || b.hasHint) && Math.abs(a.cx - b.cx) < (a.w + b.w) * 0.52 && Math.abs(a.cy - b.cy) < (a.h + b.h) * 0.58) {
        hintsCollide = true;
      }
    }
  }

  rawPts.forEach((pt) => {
    const fx = hintsCollide ? pt.autoX : ((pt.cx - viewport.x - padX) / usableW);
    const fy = hintsCollide ? pt.autoY : ((pt.cy - viewport.y - padY) / usableH);
    positioned.set(pt.n.id, {
      ...pt.n,
      cx: Math.round(viewport.x + padX + fx * usableW),
      cy: Math.round(viewport.y + padY + fy * usableH),
      w: pt.w,
      h: pt.h,
    });
  });

  return positioned;
}

/**
 * Sample a deterministic point along a cubic Bezier curve at t in [0, 1].
 */
function cubicBezierPoint(p0, p1, p2, p3, t) {
  const mt = 1 - t;
  return {
    x: Number((mt ** 3 * p0.x + 3 * mt ** 2 * t * p1.x + 3 * mt * t ** 2 * p2.x + t ** 3 * p3.x).toFixed(1)),
    y: Number((mt ** 3 * p0.y + 3 * mt ** 2 * t * p1.y + 3 * mt * t ** 2 * p2.y + t ** 3 * p3.y).toFixed(1)),
  };
}

function edgeCurveSpec(src, dst) {
  const start = { x: src.cx + src.w / 2 - 4, y: src.cy };
  const end = { x: dst.cx - dst.w / 2 - 6, y: dst.cy };
  const dx = Math.max(60, Math.abs(end.x - start.x) * 0.48);
  const c1 = { x: start.x + dx, y: start.y };
  const c2 = { x: end.x - dx, y: end.y };
  const d = `M ${start.x} ${start.y} C ${c1.x} ${c1.y}, ${c2.x} ${c2.y}, ${end.x} ${end.y}`;
  const approxLen = Math.round(Math.hypot(end.x - start.x, end.y - start.y) * 1.18 + 20);
  return { d, start, c1, c2, end, approxLen };
}

function safeId(prefix, id) {
  return `${prefix}-${String(id).replace(/[^a-zA-Z0-9_-]/g, '_')}`;
}

function resolveEventTime(ev, shotStart, shotDur) {
  if (Number.isFinite(Number(ev.time_seconds)) && ev.time_seconds !== null) {
    return Number((shotStart + Math.max(0, Math.min(shotDur - 0.1, Number(ev.time_seconds)))).toFixed(3));
  }
  const ratio = Number.isFinite(Number(ev.offset_ratio)) ? Number(ev.offset_ratio) : 0;
  return Number((shotStart + Math.max(0, Math.min(shotDur - 0.1, shotDur * ratio))).toFixed(3));
}

function renderGraphSvg(shot, viewport, animLines, shotStart, shotDur) {
  const nodes = Array.isArray(shot.nodes) ? shot.nodes : [];
  const edges = Array.isArray(shot.edges) ? shot.edges : [];
  if (!nodes.length) return '';

  const positioned = layoutDirectedGraph(nodes, edges, { x: 0, y: 0, width: viewport.width, height: viewport.height });
  const curveMap = new Map();
  const sid = shot.shot_id;
  const edgeEls = [];
  const pulseEls = [];

  edges.forEach((e) => {
    const src = positioned.get(e.from_id);
    const dst = positioned.get(e.to_id);
    if (!src || !dst) return;
    const spec = edgeCurveSpec(src, dst);
    curveMap.set(e.id, spec);
    const eid = safeId(sid, `edge-${e.id}`);
    const mid = cubicBezierPoint(spec.start, spec.c1, spec.c2, spec.end, 0.5);
    const dashInit = e.initial_visible ? 0 : spec.approxLen;
    edgeEls.push(`
      <g id="${eid}" data-edge-id="${escapeHtml(e.id)}" style="opacity:${e.initial_visible ? 1 : 0};">
        <path id="${eid}-path" d="${spec.d}" stroke="${e.is_inferred ? '#64748b' : '#1e2022'}" stroke-width="5.5" stroke-linecap="round" fill="none"
          ${e.is_inferred ? '' : `stroke-dasharray="${spec.approxLen}" stroke-dashoffset="${dashInit}"`}
          marker-end="url(#${safeId(sid, 'arrow')})" />
        ${e.label ? `<g transform="translate(${mid.x}, ${mid.y - 18})"><rect x="-34" y="-14" width="68" height="26" rx="8" fill="#fffdf5" stroke="#1e2022" stroke-width="2"/><text x="0" y="5" text-anchor="middle" font-size="15" font-weight="800" fill="#1a535c">${escapeHtml(e.label)}</text></g>` : ''}
      </g>`);
  });

  const nodeEls = [];
  nodes.forEach((n) => {
    const p = positioned.get(n.id);
    const nid = safeId(sid, `node-${n.id}`);
    const col = ROLE_COLORS[n.color_role] || ROLE_COLORS.neutral;
    const initOp = n.initial_visible ? 1 : 0;
    if (n.node_kind === 'op') {
      nodeEls.push(`
        <g id="${nid}" data-node-id="${escapeHtml(n.id)}" transform="translate(${p.cx}, ${p.cy})" style="opacity:${initOp};">
          <circle id="${nid}-shape" cx="0" cy="0" r="${p.w / 2}" fill="${col.fill}" stroke="${col.stroke}" stroke-width="5.5" />
          <text id="${nid}-label" x="0" y="13" text-anchor="middle" font-family="${DESIGN_TOKENS.typography.monoFont}" font-size="40" font-weight="900" fill="${col.stroke}">${escapeHtml(n.label)}</text>
          ${n.value_text ? `<text id="${nid}-val" x="0" y="${p.w / 2 + 28}" text-anchor="middle" font-family="${DESIGN_TOKENS.typography.monoFont}" font-size="19" font-weight="800" fill="#1a535c">${escapeHtml(n.value_text)}</text>` : ''}
        </g>`);
    } else {
      const rx = -p.w / 2;
      const ry = -p.h / 2;
      nodeEls.push(`
        <g id="${nid}" data-node-id="${escapeHtml(n.id)}" transform="translate(${p.cx}, ${p.cy})" style="opacity:${initOp};">
          <rect id="${nid}-shape" x="${rx}" y="${ry}" width="${p.w}" height="${p.h}" rx="18" fill="${col.fill}" stroke="${col.stroke}" stroke-width="5" />
          <rect x="${rx}" y="${ry}" width="${p.w}" height="38" rx="14" fill="${col.badge}" />
          <text id="${nid}-label" x="0" y="${ry + 27}" text-anchor="middle" font-size="22" font-weight="800" fill="${col.text}">${escapeHtml(n.label)}</text>
          <text id="${nid}-val" x="0" y="${ry + 68}" text-anchor="middle" font-family="${DESIGN_TOKENS.typography.monoFont}" font-size="22" font-weight="800" fill="#1e2022">${escapeHtml(n.value_text || '')}</text>
          <text id="${nid}-sec" x="0" y="${ry + 96}" text-anchor="middle" font-family="${DESIGN_TOKENS.typography.monoFont}" font-size="19" font-weight="800" fill="#b45309">${escapeHtml(n.secondary_text || '')}</text>
        </g>`);
    }
  });

  // Schedule all graph animations deterministically
  (shot.animations || []).forEach((ev, idx) => {
    const at = resolveEventTime(ev, shotStart, shotDur);
    const dur = Number(ev.duration_seconds || 0.55);
    const isNode = positioned.has(ev.target_id);
    const isEdge = curveMap.has(ev.target_id);

    if (ev.action === 'reveal' && isNode) {
      const nid = safeId(sid, `node-${ev.target_id}`);
      animLines.push(`tl.fromTo('#${nid}', { opacity: 0, scale: 0.72 }, { opacity: 1, scale: 1, duration: ${dur}, ease: 'back.out(1.6)', transformOrigin: 'center center', immediateRender: false }, ${at});`);
    } else if (ev.action === 'draw' && isEdge) {
      const eid = safeId(sid, `edge-${ev.target_id}`);
      animLines.push(`tl.set('#${eid}', { opacity: 1 }, ${at});`);
      animLines.push(`tl.to('#${eid}-path', { strokeDashoffset: 0, duration: ${dur}, ease: 'power2.out' }, ${at});`);
    } else if (ev.action === 'hide' && (isNode || isEdge)) {
      const tid = safeId(sid, isNode ? `node-${ev.target_id}` : `edge-${ev.target_id}`);
      animLines.push(`tl.to('#${tid}', { opacity: 0, duration: ${dur} }, ${at});`);
    } else if (ev.action === 'highlight' && isNode) {
      const nid = safeId(sid, `node-${ev.target_id}`);
      animLines.push(`tl.to('#${nid}-shape', { stroke: '#f59e0b', strokeWidth: 8, duration: ${dur * 0.6} }, ${at});`);
      animLines.push(`tl.to('#${nid}', { scale: 1.07, duration: ${dur * 0.5}, ease: 'back.out(1.4)', transformOrigin: 'center center' }, ${at});`);
    } else if (ev.action === 'dim' && (isNode || isEdge)) {
      const tid = safeId(sid, isNode ? `node-${ev.target_id}` : `edge-${ev.target_id}`);
      animLines.push(`tl.to('#${tid}', { opacity: 0.35, duration: ${dur} }, ${at});`);
    } else if (ev.action === 'update_value' && isNode) {
      const nid = safeId(sid, `node-${ev.target_id}`);
      if (ev.new_value !== null && ev.new_value !== undefined) {
        animLines.push(`tl.set('#${nid}-val', { textContent: ${JSON.stringify(String(ev.new_value))} }, ${at});`);
      }
      if (ev.new_secondary_value !== null && ev.new_secondary_value !== undefined) {
        animLines.push(`tl.set('#${nid}-sec', { textContent: ${JSON.stringify(String(ev.new_secondary_value))} }, ${at});`);
      }
      animLines.push(`tl.fromTo('#${nid}', { scale: 1.14 }, { scale: 1.0, duration: 0.38, ease: 'back.out(1.8)', transformOrigin: 'center center', immediateRender: false }, ${at});`);
      animLines.push(`tl.to('#${nid}-shape', { stroke: '#f59e0b', strokeWidth: 7, duration: 0.25 }, ${at});`);
    } else if ((ev.action === 'trace_edge' || ev.action === 'reverse_trace') && isEdge) {
      const spec = curveMap.get(ev.target_id);
      const isRev = ev.action === 'reverse_trace';
      const pid = safeId(sid, `pulse-${idx}`);
      const pColor = isRev ? '#f59e0b' : '#1a535c';
      const startPt = isRev ? spec.end : spec.start;
      const eid = safeId(sid, `edge-${ev.target_id}`);
      pulseEls.push(`
        <g id="${pid}" transform="translate(${startPt.x}, ${startPt.y})" style="opacity:0;">
          <circle cx="0" cy="0" r="14" fill="${pColor}" stroke="#1e2022" stroke-width="3" />
          ${ev.pulse_label ? `<rect x="-38" y="-44" width="76" height="26" rx="8" fill="${pColor}" stroke="#1e2022" stroke-width="2"/><text x="0" y="-26" text-anchor="middle" font-family="${DESIGN_TOKENS.typography.monoFont}" font-size="16" font-weight="900" fill="#ffffff">${escapeHtml(ev.pulse_label)}</text>` : ''}
        </g>`);
      animLines.push(`tl.set('#${eid}', { opacity: 1 }, ${at});`);
      animLines.push(`tl.to('#${eid}-path', { stroke: '${pColor}', strokeWidth: 7.5, duration: 0.2 }, ${at});`);
      animLines.push(`tl.set('#${pid}', { opacity: 1, x: ${startPt.x}, y: ${startPt.y} }, ${at});`);
      // Sample 10 deterministic Bezier points so HyperFrames seeking matches playback identically
      const steps = 10;
      const segDur = Number((dur / steps).toFixed(3));
      for (let s = 1; s <= steps; s++) {
        const u = isRev ? 1 - s / steps : s / steps;
        const pt = cubicBezierPoint(spec.start, spec.c1, spec.c2, spec.end, u);
        animLines.push(`tl.to('#${pid}', { x: ${pt.x}, y: ${pt.y}, duration: ${segDur}, ease: 'none' }, ${(at + (s - 1) * segDur).toFixed(3)});`);
      }
      animLines.push(`tl.to('#${pid}', { opacity: 0, duration: 0.18 }, ${(at + dur).toFixed(3)});`);
      animLines.push(`tl.to('#${eid}-path', { stroke: '#1e2022', strokeWidth: 5.5, duration: 0.25 }, ${(at + dur).toFixed(3)});`);
    }
  });

  return `
    <svg id="${safeId(sid, 'graph-svg')}" viewBox="0 0 ${viewport.width} ${viewport.height}" width="${viewport.width}" height="${viewport.height}" style="display:block;overflow:visible;">
      <defs>
        <marker id="${safeId(sid, 'arrow')}" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
          <path d="M 1 1 L 11 6 L 1 11 z" fill="#1e2022" />
        </marker>
      </defs>
      ${edgeEls.join('\n')}
      ${nodeEls.join('\n')}
      ${pulseEls.join('\n')}
    </svg>`;
}

function renderObjectsHtml(shot, viewport, doodleRegistry, techRegistry, animLines, shotStart, shotDur) {
  const objects = Array.isArray(shot.objects) ? shot.objects : [];
  if (!objects.length) return '';
  const sid = shot.shot_id;
  const parts = [];
  const objIds = new Set();

  objects.forEach((o) => {
    objIds.add(o.id);
    const oid = safeId(sid, `obj-${o.id}`);
    const x = Math.round((o.x ?? 0.5) * viewport.width);
    const y = Math.round((o.y ?? 0.5) * viewport.height);
    const op = o.initial_visible ? 1 : 0;
    if (o.type === 'equation') {
      parts.push(`<div id="${oid}" class="rs-card" style="position:absolute;left:${x}px;top:${y}px;transform:translate(-50%,-50%);padding:16px 28px;background:#fff8e1;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:32px;font-weight:900;color:#1a535c;opacity:${op};">${escapeHtml(o.text || '')}</div>`);
    } else if (o.type === 'value') {
      parts.push(`<div id="${oid}" style="position:absolute;left:${x}px;top:${y}px;transform:translate(-50%,-50%);padding:10px 20px;border:3px solid #1e2022;border-radius:12px;background:#e6f4f1;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:26px;font-weight:900;color:#1a535c;opacity:${op};">${escapeHtml(o.text || '')}</div>`);
    } else if (o.type === 'doodle') {
      const d = doodleRegistry ? doodleRegistry.resolve(o.asset_name || o.text || 'code') : null;
      parts.push(`<div id="${oid}" style="position:absolute;left:${x}px;top:${y}px;transform:translate(-50%,-50%);opacity:${op};text-align:center;">${d?.path ? `<img src="${escapeHtml(d.path)}" alt="${escapeHtml(o.text || '')}" style="width:92px;height:92px;"/>` : ''}${o.text ? `<div style="font-size:20px;font-weight:800;margin-top:6px;">${escapeHtml(o.text)}</div>` : ''}</div>`);
    } else if (o.type === 'tech_logo') {
      const logo = techRegistry ? techRegistry.resolve(o.asset_name || o.text || '') : null;
      parts.push(`<div id="${oid}" class="rs-card" style="position:absolute;left:${x}px;top:${y}px;transform:translate(-50%,-50%);padding:20px 26px;display:flex;align-items:center;gap:14px;opacity:${op};">${logo?.path ? `<img src="${escapeHtml(logo.path)}" alt="${escapeHtml(o.text || '')}" style="width:52px;height:52px;"/>` : ''}<span style="font-size:26px;font-weight:800;">${escapeHtml(o.text || o.asset_name || '')}</span></div>`);
    } else if (o.type === 'rect') {
      const w = Math.round((o.w ?? 0.22) * viewport.width);
      const h = Math.round((o.h ?? 0.14) * viewport.height);
      parts.push(`<div id="${oid}" class="rs-card" style="position:absolute;left:${x - w / 2}px;top:${y - h / 2}px;width:${w}px;height:${h}px;opacity:${op};display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:800;">${escapeHtml(o.text || '')}</div>`);
    } else {
      parts.push(`<div id="${oid}" style="position:absolute;left:${x}px;top:${y}px;transform:translate(-50%,-50%);font-size:26px;font-weight:800;color:#1e2022;opacity:${op};">${escapeHtml(o.text || '')}</div>`);
    }
  });

  (shot.animations || []).forEach((ev) => {
    if (!objIds.has(ev.target_id)) return;
    const oid = safeId(sid, `obj-${ev.target_id}`);
    const at = resolveEventTime(ev, shotStart, shotDur);
    const dur = Number(ev.duration_seconds || 0.45);
    if (ev.action === 'reveal') {
      animLines.push(`tl.fromTo('#${oid}', { opacity: 0, y: 16 }, { opacity: 1, y: 0, duration: ${dur}, ease: 'power2.out', immediateRender: false }, ${at});`);
    } else if (ev.action === 'hide') {
      animLines.push(`tl.to('#${oid}', { opacity: 0, duration: ${dur} }, ${at});`);
    } else if (ev.action === 'update_value' && ev.new_value !== undefined) {
      animLines.push(`tl.set('#${oid}', { textContent: ${JSON.stringify(String(ev.new_value))} }, ${at});`);
    } else if (ev.action === 'highlight') {
      animLines.push(`tl.to('#${oid}', { scale: 1.08, duration: ${dur} }, ${at});`);
    }
  });

  return parts.join('\n');
}

/**
 * Render a single dynamic shot to HTML + deterministic GSAP commands.
 */
export function renderShot(shot, context = {}) {
  const {
    brandLabel = 'RepoSketch',
    doodleRegistry = null,
    techRegistry = null,
  } = context;

  const sid = shot.shot_id;
  const layout = shot.layout || 'full_graph';
  const shotStart = Number(shot.start_seconds || 0);
  const shotDur = Number(shot.duration_seconds || 8);
  const showCharacter = Boolean(shot.character?.visible);
  const hideMascot = !showCharacter;
  const animLines = [];

  const provLabel = shot.provenance === 'verified_source'
    ? 'Verified pinned source'
    : (shot.provenance === 'documented_example' ? 'Documented example' : 'Illustrative example');
  const underlineD = sketchUnderlinePath(0, 14, 420, { seed: sid.length + 11 });

  const headerHtml = `
    <div class="rs-top-tape"></div>
    <div class="rs-brand-pill">${escapeHtml(brandLabel)}</div>
    <div style="position:absolute;top:40px;left:${hideMascot ? 72 : 520}px;right:250px;">
      <span class="rs-scene-badge">${escapeHtml(layout.replace(/_/g, ' '))} · ${escapeHtml(provLabel)}</span>
      <h1 style="margin:8px 0 4px;font-size:48px;font-weight:800;line-height:1.08;color:${DESIGN_TOKENS.colors.ink};">${escapeHtml(shot.title || '')}</h1>
      <svg viewBox="0 0 440 24" width="440" height="18" fill="none" style="display:block;"><path d="${underlineD}" stroke="${DESIGN_TOKENS.colors.amber}" stroke-width="7" stroke-linecap="round"/></svg>
      ${shot.subtitle ? `<div style="font-size:20px;font-weight:700;color:${DESIGN_TOKENS.colors.teal};margin-top:2px;">${escapeHtml(shot.subtitle)}</div>` : ''}
    </div>`;

  let contentHtml = '';
  const camId = safeId(sid, 'cam');

  if (layout === 'full_graph') {
    const vp = { width: 1760, height: 670 };
    const graphHtml = renderGraphSvg(shot, vp, animLines, shotStart, shotDur);
    const objHtml = renderObjectsHtml(shot, vp, doodleRegistry, techRegistry, animLines, shotStart, shotDur);
    contentHtml = `
      <div class="rs-card" style="position:absolute;left:80px;top:210px;width:${vp.width}px;height:${vp.height}px;overflow:hidden;background:#fffdf5;">
        <div id="${camId}" style="width:100%;height:100%;transform-origin:center center;position:relative;">
          ${graphHtml}
          ${objHtml}
        </div>
      </div>`;
  } else if (layout === 'code_with_graph') {
    const snippet = shot.code_snippet || {};
    const startLine = Number(snippet.start_line || 1);
    const lines = String(snippet.code || '').replace(/\r\n/g, '\n').split('\n').slice(0, 20);
    const graphVp = { width: 920, height: 670 };
    const graphHtml = renderGraphSvg(shot, graphVp, animLines, shotStart, shotDur);
    contentHtml = `
      <div class="rs-card" style="position:absolute;left:70px;top:210px;width:830px;height:670px;overflow:hidden;background:#fcfaf2;">
        <div style="padding:12px 22px;background:${DESIGN_TOKENS.colors.teal};color:#fff;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:18px;font-weight:700;display:flex;justify-content:space-between;">
          <span>${escapeHtml(snippet.path || 'source.py')}</span>
          <span style="opacity:0.85;">${escapeHtml(String(snippet.commit_sha || '').slice(0, 12))}</span>
        </div>
        <pre style="margin:0;padding:18px 18px;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:21px;line-height:1.54;overflow:hidden;">${lines.map((ln, idx) => {
          const num = startLine + idx;
          return `<div id="${safeId(sid, `line-${num}`)}" style="display:flex;gap:14px;padding:2px 8px;border-radius:6px;border-left:4px solid transparent;"><span style="color:#9ca3af;min-width:34px;text-align:right;">${num}</span><span>${highlightCodeLine(ln, snippet.language || 'python')}</span></div>`;
        }).join('')}</pre>
      </div>
      <div class="rs-card" style="position:absolute;left:930px;top:210px;width:${graphVp.width}px;height:${graphVp.height}px;overflow:hidden;background:#fffdf5;">
        <div id="${camId}" style="width:100%;height:100%;transform-origin:center center;position:relative;">
          ${graphHtml}
        </div>
      </div>`;

    // Synchronized code line highlights
    (shot.animations || []).forEach((ev) => {
      if (ev.action !== 'highlight_code_lines') return;
      const at = resolveEventTime(ev, shotStart, shotDur);
      const hiSet = new Set((ev.highlight_lines || []).map(Number));
      lines.forEach((_, idx) => {
        const num = startLine + idx;
        const on = hiSet.has(num);
        const lid = safeId(sid, `line-${num}`);
        animLines.push(`tl.to('#${lid}', { backgroundColor: '${on ? DESIGN_TOKENS.colors.amberSoft : 'transparent'}', borderLeftColor: '${on ? DESIGN_TOKENS.colors.amber : 'transparent'}', opacity: ${on ? 1 : 0.42}, duration: 0.28 }, ${at});`);
      });
    });
  } else if (layout === 'centered_equation') {
    const terms = Array.isArray(shot.equation_terms) ? shot.equation_terms : [];
    const vp = { width: 1760, height: 670 };
    const objHtml = renderObjectsHtml(shot, vp, doodleRegistry, techRegistry, animLines, shotStart, shotDur);
    contentHtml = `
      <div id="${camId}" style="position:absolute;left:80px;top:210px;width:${vp.width}px;height:${vp.height}px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:34px;">
        <div style="display:flex;align-items:center;justify-content:center;gap:22px;flex-wrap:wrap;">
          ${terms.map((term, i) => `<div id="${safeId(sid, `term-${i}`)}" class="rs-card" style="padding:26px 38px;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:48px;font-weight:900;color:${i % 2 === 0 ? '#1a535c' : '#b45309'};background:${i % 2 === 0 ? '#fffdf5' : '#fef3c7'};opacity:0;">${escapeHtml(term)}</div>`).join('')}
        </div>
        ${objHtml}
      </div>`;
    terms.forEach((_, i) => {
      const at = Number((shotStart + 0.3 + i * ((shotDur * 0.72) / Math.max(1, terms.length))).toFixed(3));
      animLines.push(`tl.fromTo('#${safeId(sid, `term-${i}`)}', { opacity: 0, y: 24, scale: 0.9 }, { opacity: 1, y: 0, scale: 1, duration: 0.45, ease: 'back.out(1.6)', immediateRender: false }, ${at});`);
    });
  } else {
    // hero_demo / split_demo / comparison / tech_grid / full_code fallback renderer using typed objects
    const vp = hideMascot ? { width: 1760, height: 670 } : { width: 1280, height: 670 };
    const leftX = hideMascot ? 80 : 540;
    const graphHtml = (shot.nodes || []).length ? renderGraphSvg(shot, vp, animLines, shotStart, shotDur) : '';
    const objHtml = renderObjectsHtml(shot, vp, doodleRegistry, techRegistry, animLines, shotStart, shotDur);
    contentHtml = `
      <div id="${camId}" style="position:absolute;left:${leftX}px;top:210px;width:${vp.width}px;height:${vp.height}px;position:absolute;">
        ${graphHtml}
        ${objHtml}
      </div>`;
  }

  // Camera zoom_to / pan_to events
  (shot.animations || []).forEach((ev) => {
    if (ev.action === 'zoom_to') {
      const at = resolveEventTime(ev, shotStart, shotDur);
      const z = Number(ev.zoom || 1.15);
      animLines.push(`tl.to('#${camId}', { scale: ${z}, duration: ${Number(ev.duration_seconds || 0.7)}, ease: 'power2.inOut' }, ${at});`);
    } else if (ev.action === 'pan_to') {
      const at = resolveEventTime(ev, shotStart, shotDur);
      animLines.push(`tl.to('#${camId}', { x: ${Number(ev.pan_x || 0)}, y: ${Number(ev.pan_y || 0)}, duration: ${Number(ev.duration_seconds || 0.7)}, ease: 'power2.inOut' }, ${at});`);
    }
  });

  return {
    ok: true,
    errors: [],
    warnings: [],
    hideMascot,
    html: `<section class="rs-shot" id="${escapeHtml(sid)}" data-layout="${escapeHtml(layout)}" style="position:absolute;inset:0;opacity:0;">\n${headerHtml}\n${contentHtml}\n</section>`,
    script: animLines.join('\n'),
  };
}
