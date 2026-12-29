/**
 * Reusable Educational Scene Template Registry (Milestone 6 + Visual Quality Correction).
 * Supports all 9 canonical RepoSketch templates:
 *   mascot_intro, problem_solution, tech_stack, diagram_overview, diagram_focus,
 *   user_flow, code_walkthrough, app_screenshot, mascot_outro
 *
 * Visual Quality Principles:
 * - Zero literal placeholder text ("Problem", "Solution", generic HTTP lifecycle).
 * - Multi-beat visual progression anchored to measured narration phrase timings.
 * - Readable typography & full-frame visual utilization.
 * - Strict escaping: never executes LLM-generated HTML or JS.
 */

import { DESIGN_TOKENS } from '../design/designSystem.js';
import { renderArchitectureDiagram, computeCameraTransform } from '../diagrams/DiagramRenderer.js';
import { sketchUnderlinePath, sketchArrow } from '../animations/sketchDraw.js';

export const SUPPORTED_TEMPLATES = Object.freeze([
  'mascot_intro',
  'problem_solution',
  'tech_stack',
  'diagram_overview',
  'diagram_focus',
  'user_flow',
  'code_walkthrough',
  'app_screenshot',
  'mascot_outro',
]);

const PLACEHOLDER_RE = /^\s*(?:problem|solution|tbd|todo|placeholder|lorem ipsum|title|content|example)\s*$/i;

function isPlaceholder(val) {
  if (val == null) return true;
  const s = String(val).trim();
  return s.length < 4 || PLACEHOLDER_RE.test(s);
}

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Lightweight local syntax highlighter for Python/JS snippets (no CDN, no eval).
 */
export function highlightCodeLine(line, language = 'python') {
  const esc = escapeHtml(line);
  if (language === 'python' || language === 'py') {
    const trimmed = esc.trimStart();
    if (trimmed.startsWith('#')) {
      return `<span style="color:#6b7280;font-style:italic">${esc}</span>`;
    }
    return esc
      .replace(/(&quot;[^&]*?&quot;|&#39;[^&]*?&#39;)/g, '<span style="color:#15803d">$1</span>')
      .replace(/\b(from|import|def|class|return|if|elif|else|for|in|with|as|async|await|try|except|None|True|False|self|lambda|and|or|not)\b/g,
        '<span style="color:#1a535c;font-weight:800">$1</span>')
      .replace(/(@[A-Za-z_][A-Za-z0-9_.]*)/g, '<span style="color:#b45309;font-weight:700">$1</span>');
  }
  return esc.replace(/\b(const|let|var|function|return|import|export|async|await|if|else)\b/g,
    '<span style="color:#1a535c;font-weight:800">$1</span>');
}

function validateSceneInput(scene) {
  const errors = [];
  if (!scene || typeof scene !== 'object') {
    return ['Scene configuration must be an object.'];
  }
  if (!scene.scene_id) errors.push('Missing required scene_id.');
  if (!SUPPORTED_TEMPLATES.includes(scene.template)) {
    errors.push(`Unsupported template '${scene.template}'. Supported: ${SUPPORTED_TEMPLATES.join(', ')}`);
  }
  const dur = Number(scene.duration_seconds);
  if (!Number.isFinite(dur) || dur <= 0) {
    errors.push(`Invalid measured duration_seconds: ${scene.duration_seconds}`);
  }
  if (scene.template === 'problem_solution') {
    const prob = scene.problem_text ?? scene.visual_elements?.[0]?.content;
    const sol = scene.solution_text ?? scene.visual_elements?.[1]?.content;
    if (isPlaceholder(prob) || isPlaceholder(sol)) {
      errors.push('problem_solution scene requires concrete, non-placeholder problem_text and solution_text.');
    }
  }
  if (scene.template === 'user_flow') {
    const steps = Array.isArray(scene.flow_steps) ? scene.flow_steps : (Array.isArray(scene.visual_elements) ? scene.visual_elements : []);
    if (steps.length < 2) {
      errors.push('user_flow scene requires at least 2 project-specific flow_steps.');
    }
  }
  return errors;
}

/**
 * Resolve beat absolute start time within scene bounds.
 */
function beatAt(scene, beat, idx, totalBeats) {
  const base = Number(scene.video_start_seconds || 0);
  const dur = Math.max(1, Number(scene.duration_seconds || 1));
  if (Number.isFinite(Number(beat?.resolved_time_seconds))) {
    const local = Math.max(0.1, Math.min(dur - 0.35, Number(beat.resolved_time_seconds)));
    return Number((base + local).toFixed(3));
  }
  if (Number.isFinite(Number(beat?.start_offset_ratio))) {
    const local = Math.max(0.1, Math.min(dur - 0.35, dur * Number(beat.start_offset_ratio)));
    return Number((base + local).toFixed(3));
  }
  const ratio = (idx + 0.15) / Math.max(1, totalBeats);
  return Number((base + Math.min(dur - 0.35, dur * ratio)).toFixed(3));
}

function tStart(scene, localOffset) {
  const base = Number(scene.video_start_seconds || 0);
  return Number((base + localOffset).toFixed(3));
}

function renderBeatStripHtml(sceneId, beats) {
  const richBeats = (beats || []).filter((b) => b && (b.title || b.detail || b.equation));
  if (!richBeats.length) return '';
  return `
    <div id="${sceneId}-beat-strip" style="position:absolute;left:540px;right:100px;bottom:154px;height:144px;">
      ${richBeats.map((b, i) => `
        <div class="rs-card" id="${sceneId}-beat-card-${i}" style="position:absolute;inset:0;padding:18px 28px;display:flex;align-items:center;justify-content:space-between;gap:24px;opacity:${i === 0 ? 1 : 0};background:#fffdf5;border-left:10px solid ${DESIGN_TOKENS.colors.teal};">
          <div style="flex:1;min-width:0;">
            ${b.title ? `<div style="font-size:17px;font-weight:800;color:${DESIGN_TOKENS.colors.amberDark};text-transform:uppercase;letter-spacing:0.8px;">${escapeHtml(b.title)}</div>` : ''}
            ${b.detail ? `<div style="font-size:24px;font-weight:700;color:${DESIGN_TOKENS.colors.ink};line-height:1.28;margin-top:4px;">${escapeHtml(b.detail)}</div>` : ''}
          </div>
          ${b.equation ? `<div style="padding:12px 22px;border:3px solid ${DESIGN_TOKENS.colors.ink};border-radius:14px;background:${DESIGN_TOKENS.colors.tealSoft};font-family:${DESIGN_TOKENS.typography.monoFont};font-size:25px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};white-space:nowrap;">${escapeHtml(b.equation)}</div>` : ''}
        </div>`).join('')}
    </div>`;
}

/**
 * Render the body HTML + deterministic GSAP setup commands for a single scene.
 */
export function renderSceneTemplate(scene, context = {}) {
  const errors = validateSceneInput(scene);
  if (errors.length) {
    return { ok: false, errors, html: '', script: '', warnings: [] };
  }

  const {
    doodleRegistry,
    techRegistry,
    architectureArtifact,
    screenshotFixtures = {},
    brandLabel = 'RepoSketch',
  } = context;

  const warnings = [];
  const duration = Number(scene.duration_seconds);
  const title = escapeHtml(scene.title || '');
  const subtitle = escapeHtml(scene.subtitle || scene.learning_objective || '');
  const t = scene.template;
  const beats = Array.isArray(scene.visual_beats) ? scene.visual_beats : [];
  const hideMascot = scene.show_mascot === false || t === 'diagram_overview' || t === 'code_walkthrough';
  const underlineD = sketchUnderlinePath(0, 14, 520, { seed: scene.scene_id.length + 7 });
  const headerHtml = `
    <div class="rs-top-tape"></div>
    <div class="rs-brand-pill">${escapeHtml(brandLabel)}</div>
    <div style="position:absolute;top:46px;left:${hideMascot ? 64 : 540}px;right:260px;">
      <span class="rs-scene-badge">${escapeHtml(t.replace(/_/g, ' '))}</span>
      <h1 style="margin:10px 0 6px;font-size:${DESIGN_TOKENS.typography.sizes.headline}px;font-weight:800;line-height:1.08;color:${DESIGN_TOKENS.colors.ink};">${title}</h1>
      <svg viewBox="0 0 540 28" width="540" height="22" fill="none" style="display:block;"><path d="${underlineD}" stroke="${DESIGN_TOKENS.colors.amber}" stroke-width="8" stroke-linecap="round"/></svg>
      ${subtitle ? `<p style="margin:4px 0 0;font-size:22px;font-weight:600;color:${DESIGN_TOKENS.colors.teal};">${subtitle}</p>` : ''}
    </div>`;

  let bodyHtml = '';
  const animLines = [];

  if (t === 'mascot_intro' || t === 'mascot_outro') {
    const bulletItems = (scene.visual_elements || []).slice(0, 4);
    const richBeats = beats.filter((b) => b && (b.title || b.detail || b.equation));
    const rawCopy = String(scene.summary || scene.original_narration || '').trim();
    const copyWords = rawCopy ? rawCopy.split(/\s+/) : [];
    const wordHtml = copyWords.map((w, wi) => `<span id="${scene.scene_id}-hw-${wi}" style="display:inline-block;padding:1px 5px;border-radius:7px;transition:none;">${escapeHtml(w)}</span>`).join(' ');
    const cardsFromBeats = !bulletItems.length && richBeats.length > 0;
    bodyHtml = `
      <div class="rs-card" id="${scene.scene_id}-hero" style="position:absolute;left:540px;top:248px;width:1280px;padding:36px 46px;background:#fffdf5;">
        <div style="font-size:18px;font-weight:800;color:${DESIGN_TOKENS.colors.amberDark};text-transform:uppercase;letter-spacing:1px;margin-bottom:10px;">
          ${t === 'mascot_intro' ? 'Intro & Purpose' : 'Key Takeaways'}
        </div>
        <p style="margin:0;font-size:33px;font-weight:700;line-height:1.38;color:${DESIGN_TOKENS.colors.ink};">${wordHtml}</p>
      </div>
      ${cardsFromBeats ? `
        <div style="position:absolute;left:540px;top:528px;width:1280px;display:grid;grid-template-columns:repeat(${Math.min(3, Math.max(1, Math.min(3, richBeats.length)))}, 1fr);gap:22px;">
          ${richBeats.slice(0, 3).map((b, i) => `
            <div class="rs-card" id="${scene.scene_id}-concept-${i}" style="padding:24px 26px;opacity:0;background:${i === 1 ? DESIGN_TOKENS.colors.amberSoft : (i === 2 ? DESIGN_TOKENS.colors.tealSoft : '#fffdf5')};border-top:8px solid ${i === 1 ? DESIGN_TOKENS.colors.amber : DESIGN_TOKENS.colors.teal};">
              <div style="font-size:17px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};text-transform:uppercase;">${escapeHtml(b.title || `Point ${i + 1}`)}</div>
              <div style="font-size:23px;font-weight:700;color:${DESIGN_TOKENS.colors.ink};line-height:1.3;margin-top:8px;">${escapeHtml(b.detail || '')}</div>
              ${b.equation ? `<div style="margin-top:14px;display:inline-block;padding:6px 14px;border-radius:10px;background:#fff;border:3px solid ${DESIGN_TOKENS.colors.ink};font-family:${DESIGN_TOKENS.typography.monoFont};font-size:20px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(b.equation)}</div>` : ''}
            </div>`).join('')}
        </div>` : (bulletItems.length ? `
        <div style="position:absolute;left:540px;top:540px;width:1280px;display:flex;flex-wrap:wrap;gap:18px;">
          ${bulletItems.map((el, i) => `
            <div class="rs-card" id="${scene.scene_id}-pill-${i}" style="padding:18px 26px;opacity:0;background:${i === 0 ? DESIGN_TOKENS.colors.amberSoft : DESIGN_TOKENS.colors.tealSoft};font-size:23px;font-weight:800;">
              ${escapeHtml(el.content || el.element_id)}
            </div>`).join('')}
        </div>` : '')}`;

    animLines.push(`tl.fromTo('#${scene.scene_id}-hero', { opacity: 0, y: 22 }, { opacity: 1, y: 0, duration: 0.5, ease: 'power2.out', immediateRender: false }, ${tStart(scene, 0.15)});`);
    // Live word-by-word highlight as narration progresses on hero card
    if (copyWords.length > 0) {
      const hiSpan = Math.min(duration * 0.72, Math.max(4.0, copyWords.length * 0.36));
      const perWord = hiSpan / copyWords.length;
      copyWords.forEach((_, wi) => {
        const at = Number(tStart(scene, 0.45 + wi * perWord).toFixed(3));
        animLines.push(`tl.set('#${scene.scene_id}-hw-${wi}', { backgroundColor: '${DESIGN_TOKENS.colors.amberSoft}', color: '#92400e' }, ${at});`);
        if (wi > 0) {
          animLines.push(`tl.set('#${scene.scene_id}-hw-${wi - 1}', { backgroundColor: 'transparent', color: '${DESIGN_TOKENS.colors.ink}' }, ${at});`);
        }
      });
      animLines.push(`tl.set('#${scene.scene_id}-hw-${copyWords.length - 1}', { backgroundColor: 'transparent', color: '${DESIGN_TOKENS.colors.ink}' }, ${Number(tStart(scene, 0.45 + hiSpan + 0.35).toFixed(3))});`);
    }
    if (cardsFromBeats) {
      richBeats.slice(0, 3).forEach((b, i) => {
        const at = beatAt(scene, b, i, richBeats.length);
        animLines.push(`tl.fromTo('#${scene.scene_id}-concept-${i}', { opacity: 0, y: 26, scale: 0.95 }, { opacity: 1, y: 0, scale: 1, duration: 0.45, ease: 'back.out(1.4)', immediateRender: false }, ${at});`);
      });
    } else {
      bulletItems.forEach((_, i) => {
        const at = tStart(scene, Math.min(duration - 0.8, 0.9 + i * (duration / Math.max(2, bulletItems.length + 1))));
        animLines.push(`tl.fromTo('#${scene.scene_id}-pill-${i}', { opacity: 0, y: 18 }, { opacity: 1, y: 0, duration: 0.4, immediateRender: false }, ${at.toFixed(3)});`);
      });
    }
  } else if (t === 'problem_solution') {
    const probTitle = escapeHtml(scene.problem_title || 'The Challenge');
    const solTitle = escapeHtml(scene.solution_title || 'The Approach');
    const prob = escapeHtml(scene.problem_text || scene.visual_elements?.[0]?.content || '');
    const sol = escapeHtml(scene.solution_text || scene.visual_elements?.[1]?.content || '');
    const probItems = Array.isArray(scene.problem_items) ? scene.problem_items.slice(0, 3) : [];
    const solItems = Array.isArray(scene.solution_items) ? scene.solution_items.slice(0, 3) : [];
    const arrow = sketchArrow(600, 140, 680, 140, { curve: -24, seed: 31 });
    bodyHtml = `
      <div style="position:absolute;left:540px;top:256px;width:1280px;display:grid;grid-template-columns:1fr 86px 1fr;gap:14px;align-items:stretch;">
        <div class="rs-card" id="${scene.scene_id}-problem" style="padding:32px 34px;background:${DESIGN_TOKENS.colors.dangerSoft};display:flex;flex-direction:column;gap:14px;">
          <div style="font-size:18px;font-weight:800;color:${DESIGN_TOKENS.colors.danger};text-transform:uppercase;letter-spacing:0.8px;">${probTitle}</div>
          <p style="font-size:27px;font-weight:700;margin:0;line-height:1.34;color:${DESIGN_TOKENS.colors.ink};">${prob}</p>
          ${probItems.length ? `<ul style="margin:6px 0 0;padding-left:22px;display:flex;flex-direction:column;gap:10px;font-size:22px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};">
            ${probItems.map((it, i) => `<li id="${scene.scene_id}-pi-${i}" style="opacity:0;">${escapeHtml(it)}</li>`).join('')}
          </ul>` : ''}
        </div>
        <div style="display:flex;align-items:center;justify-content:center;">
          <svg id="${scene.scene_id}-ps-arrow" viewBox="580 90 120 100" width="84" height="84" fill="none" style="opacity:0;">
            <path d="${arrow.d}" stroke="${DESIGN_TOKENS.colors.teal}" stroke-width="8" stroke-linecap="round"/>
            <path d="${arrow.head}" stroke="${DESIGN_TOKENS.colors.teal}" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        </div>
        <div class="rs-card" id="${scene.scene_id}-solution" style="padding:32px 34px;background:${DESIGN_TOKENS.colors.successSoft};opacity:0;display:flex;flex-direction:column;gap:14px;">
          <div style="font-size:18px;font-weight:800;color:${DESIGN_TOKENS.colors.success};text-transform:uppercase;letter-spacing:0.8px;">${solTitle}</div>
          <p style="font-size:27px;font-weight:700;margin:0;line-height:1.34;color:${DESIGN_TOKENS.colors.ink};">${sol}</p>
          ${solItems.length ? `<ul style="margin:6px 0 0;padding-left:22px;display:flex;flex-direction:column;gap:10px;font-size:22px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};">
            ${solItems.map((it, i) => `<li id="${scene.scene_id}-si-${i}" style="opacity:0;">${escapeHtml(it)}</li>`).join('')}
          </ul>` : ''}
        </div>
      </div>
      ${renderBeatStripHtml(scene.scene_id, beats)}`;

    animLines.push(`tl.fromTo('#${scene.scene_id}-problem', { opacity: 0, x: -24 }, { opacity: 1, x: 0, duration: 0.45, immediateRender: false }, ${tStart(scene, 0.2)});`);
    probItems.forEach((_, i) => {
      const at = Number(tStart(scene, Math.min(duration * 0.38, 1.4 + i * 2.2)).toFixed(3));
      animLines.push(`tl.to('#${scene.scene_id}-pi-${i}', { opacity: 1, duration: 0.35 }, ${at});`);
    });
    const solAt = Number(tStart(scene, Math.min(duration * 0.44, 6.5)).toFixed(3));
    animLines.push(`tl.to('#${scene.scene_id}-ps-arrow', { opacity: 1, duration: 0.35 }, ${Math.max(0.6, solAt - 0.5).toFixed(3)});`);
    animLines.push(`tl.fromTo('#${scene.scene_id}-solution', { opacity: 0, x: 24 }, { opacity: 1, x: 0, duration: 0.45, immediateRender: false }, ${solAt});`);
    solItems.forEach((_, i) => {
      const at = Number((solAt + 1.0 + i * 2.4).toFixed(3));
      if (at < Number(scene.video_start_seconds || 0) + duration - 0.5) {
        animLines.push(`tl.to('#${scene.scene_id}-si-${i}', { opacity: 1, duration: 0.35 }, ${at});`);
      }
    });
    appendBeatStripAnimations(animLines, scene, beats);
  } else if (t === 'tech_stack') {
    const rawTechs = scene.technologies || [];
    const partitioned = techRegistry ? techRegistry.partitionByContext(rawTechs) : { core: rawTechs, supporting: [] };
    const shown = [...partitioned.core].slice(0, 6);
    if (partitioned.supporting.length > 0 && shown.length < 6) {
      warnings.push(`${partitioned.supporting.length} non-core (example/dev/test) technologies kept visually separated.`);
    }
    const cols = Math.min(3, Math.max(1, shown.length));
    bodyHtml = `
      <div style="position:absolute;left:540px;top:262px;width:1280px;display:grid;grid-template-columns:repeat(${cols}, 1fr);gap:24px;">
        ${shown.map((tech, i) => {
          const logo = techRegistry ? techRegistry.resolve(tech.name) : { isFallback: true, initials: (tech.name || '?').slice(0, 2).toUpperCase(), hex: DESIGN_TOKENS.colors.teal };
          const iconHtml = logo.path
            ? `<img src="${escapeHtml(logo.path)}" alt="${escapeHtml(tech.name)}" style="width:56px;height:56px;object-fit:contain;" />`
            : `<div style="width:56px;height:56px;border-radius:14px;background:${DESIGN_TOKENS.colors.tealSoft};border:3px solid ${DESIGN_TOKENS.colors.ink};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:21px;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(logo.initials)}</div>`;
          const ctxLabel = tech.context === 'core_runtime' ? 'Core Runtime' : String(tech.context || 'Core').replace(/_/g, ' ');
          return `<div class="rs-card" id="${scene.scene_id}-tech-${i}" style="padding:28px 30px;display:flex;flex-direction:column;gap:14px;opacity:0;background:#fffdf5;">
            <div style="display:flex;align-items:center;gap:16px;">
              ${iconHtml}
              <div>
                <div style="font-size:30px;font-weight:800;color:${DESIGN_TOKENS.colors.ink};">${escapeHtml(tech.name)}</div>
                <div style="font-size:15px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};text-transform:uppercase;">${escapeHtml(ctxLabel)}${tech.version ? ` · ${escapeHtml(tech.version)}` : ''}</div>
              </div>
            </div>
            <div style="font-size:21px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};line-height:1.34;">${escapeHtml(tech.role || tech.evidence || 'Evidenced dependency')}</div>
          </div>`;
        }).join('')}
      </div>
      ${renderBeatStripHtml(scene.scene_id, beats)}
      ${partitioned.supporting.length ? `<div class="rs-version-note" style="left:540px;bottom:92px;">Excluded from core stack: ${partitioned.supporting.map((s) => `${escapeHtml(s.name)} (${escapeHtml(s.context)})`).join(', ')}</div>` : ''}`;

    shown.forEach((_, i) => {
      const at = Number((tStart(scene, 0.35 + i * Math.max(0.8, Math.min(4.0, (duration * 0.45) / Math.max(1, shown.length))))).toFixed(3));
      animLines.push(`tl.fromTo('#${scene.scene_id}-tech-${i}', { opacity: 0, y: 22, scale: 0.94 }, { opacity: 1, y: 0, scale: 1, duration: 0.45, ease: 'back.out(1.4)', immediateRender: false }, ${at});`);
      animLines.push(`tl.to('#${scene.scene_id}-tech-${i}', { borderColor: '${DESIGN_TOKENS.colors.amber}', duration: 0.25 }, ${at});`);
      if (i > 0) {
        animLines.push(`tl.to('#${scene.scene_id}-tech-${i - 1}', { borderColor: '${DESIGN_TOKENS.colors.ink}', duration: 0.25 }, ${at});`);
      }
    });
    appendBeatStripAnimations(animLines, scene, beats);
  } else if (t === 'diagram_overview' || t === 'diagram_focus') {
    const focusIds = scene.focus_component_ids || [];
    const groupComps = Array.isArray(scene.group_components) ? scene.group_components.slice(0, 6) : [];
    const hasSideCards = t === 'diagram_focus' && groupComps.length > 0;
    const fullVp = { width: 1760, height: 670 };
    const splitVp = { width: 1120, height: 670 };
    const vp = hasSideCards ? splitVp : (hideMascot ? fullVp : { width: 1280, height: 660 });
    const leftX = hasSideCards ? 70 : (hideMascot ? 80 : 540);
    // Start with ONLY neutral/dim styling when stepping through single components dynamically
    const rendered = renderArchitectureDiagram(architectureArtifact || { components: [], mermaid_source: '' }, {
      highlightComponentIds: hasSideCards ? [] : focusIds,
      dimUnrelated: t === 'diagram_focus' && !hasSideCards,
      idPrefix: `${scene.scene_id}-d`,
    });
    warnings.push(...rendered.sanitization.warnings);
    const targetNodeIds = focusIds.map((cid) => rendered.mapping.compToNode[cid] || cid);
    const overviewFull = computeCameraTransform(rendered.layout, [], fullVp);
    const camSplit = computeCameraTransform(rendered.layout, t === 'diagram_focus' ? targetNodeIds : [], splitVp);

    // Build adjacency map from architectureArtifact.connections so we highlight ONLY active component + direct neighbors
    const connList = Array.isArray(architectureArtifact?.connections) ? architectureArtifact.connections : [];
    const nodeToComp = rendered.mapping.nodeToComp || {};
    const compToNode = rendered.mapping.compToNode || {};
    const allNodeIds = Object.keys(rendered.layout.nodeBoxes || {});

    const cleanDesc = (gc, fileName) => {
      const raw = String(gc.description || '').replace(/`/g, '').trim();
      if (!raw || raw.includes('/') || raw.toLowerCase() === fileName.toLowerCase()) {
        return `Handles ${gc.name.toLowerCase()} inside this group.`;
      }
      return raw;
    };

    const sideHtml = hasSideCards ? `
      <div id="${scene.scene_id}-thought-wrap" style="position:absolute;left:1236px;top:236px;width:614px;height:640px;opacity:0;">
        <!-- Trailing comic thought-bubble dots pointing toward active diagram -->
        <div style="position:absolute;left:-44px;top:170px;width:24px;height:24px;border-radius:50%;background:#fffdf5;border:4px solid #1e2022;"></div>
        <div style="position:absolute;left:-22px;top:138px;width:34px;height:34px;border-radius:50%;background:#fffdf5;border:4px solid #1e2022;"></div>
        ${groupComps.map((gc, i) => {
          const fullPath = (gc.source_paths && gc.source_paths[0]) ? gc.source_paths[0] : '';
          const fileName = fullPath ? fullPath.split('/').pop() : gc.name;
          const desc = cleanDesc(gc, fileName);
          const fromTxt = (gc.called_from || []).map((s) => String(s).replace(/—\s*evidence:[^)]+/g, '').trim()).slice(0, 2).join(', ') || 'Entry point / callers';
          const toTxt = (gc.sends_data_to || []).map((s) => String(s).replace(/—\s*evidence:[^)]+/g, '').trim()).slice(0, 2).join(', ') || 'Returns to caller';
          return `<div id="${scene.scene_id}-gc-${i}" style="position:absolute;inset:0;padding:34px 36px;background:#fffdf5;border:5px solid #1e2022;border-radius:42px;box-shadow:8px 8px 0 rgba(30,32,34,0.14);opacity:${i === 0 ? 1 : 0};display:flex;flex-direction:column;gap:18px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
              <div style="font-size:34px;font-weight:900;color:${DESIGN_TOKENS.colors.ink};">${escapeHtml(fileName)}</div>
              <span style="padding:5px 14px;border-radius:14px;background:${DESIGN_TOKENS.colors.amberSoft};border:2px solid #f59e0b;font-size:15px;font-weight:800;color:#92400e;">${i + 1} / ${groupComps.length}</span>
            </div>
            ${fullPath ? `<div style="font-family:${DESIGN_TOKENS.typography.monoFont};font-size:17px;font-weight:700;color:${DESIGN_TOKENS.colors.teal};background:#e6f4f1;padding:6px 14px;border-radius:12px;align-self:flex-start;">${escapeHtml(fullPath)}</div>` : ''}
            <div style="margin-top:4px;">
              <div style="font-size:14px;font-weight:800;color:${DESIGN_TOKENS.colors.amberDark};text-transform:uppercase;letter-spacing:0.6px;">What it does</div>
              <div style="font-size:23px;font-weight:700;color:${DESIGN_TOKENS.colors.ink};line-height:1.34;margin-top:4px;">${escapeHtml(desc)}</div>
            </div>
            <div>
              <div style="font-size:14px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};text-transform:uppercase;letter-spacing:0.6px;">Gets called from</div>
              <div style="font-size:19px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};line-height:1.34;margin-top:4px;">${escapeHtml(fromTxt)}</div>
            </div>
            <div>
              <div style="font-size:14px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};text-transform:uppercase;letter-spacing:0.6px;">Sends data to</div>
              <div style="font-size:19px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};line-height:1.34;margin-top:4px;">${escapeHtml(toTxt)}</div>
            </div>
          </div>`;
        }).join('')}
      </div>` : '';

    bodyHtml = `
      <div class="rs-card" id="${scene.scene_id}-diag-box" style="position:absolute;left:${leftX}px;top:228px;width:${hasSideCards ? fullVp.width : vp.width}px;height:${vp.height}px;overflow:hidden;background:#fffdf5;">
        <div id="${scene.scene_id}-cam" style="width:${rendered.layout.width}px;height:${rendered.layout.height}px;transform-origin:0 0;transform:translate(${overviewFull.tx}px, ${overviewFull.ty}px) scale(${overviewFull.scale});">
          ${rendered.svg}
        </div>
      </div>
      ${sideHtml}
      <div class="rs-version-note">Source: ${escapeHtml(architectureArtifact?.provider_name || 'unavailable')} · Commit version status: ${escapeHtml(rendered.versionStatus)}${rendered.isFallback ? ' (metadata fallback)' : ''}</div>`;

    animLines.push(`tl.fromTo('#${scene.scene_id}-cam', { opacity: 0 }, { opacity: 1, duration: 0.4, immediateRender: false }, ${tStart(scene, 0.06)});`);

    if (t === 'diagram_focus' && camSplit.focusBox) {
      if (hasSideCards) {
        // 1. Start full width overview -> smoothly shrink diagram box to make space for thought bubble -> zoom in
        const openAt = Number(tStart(scene, 0.9).toFixed(3));
        animLines.push(`tl.to('#${scene.scene_id}-diag-box', { width: ${splitVp.width}, duration: 0.65, ease: 'power2.inOut' }, ${openAt});`);
        animLines.push(`tl.to('#${scene.scene_id}-cam', { x: ${camSplit.tx}, y: ${camSplit.ty}, scale: ${camSplit.scale}, duration: 0.85, ease: 'power2.inOut' }, ${openAt});`);
        animLines.push(`tl.fromTo('#${scene.scene_id}-thought-wrap', { opacity: 0, x: 40, scale: 0.94 }, { opacity: 1, x: 0, scale: 1, duration: 0.5, ease: 'back.out(1.5)', immediateRender: false }, ${Number((openAt + 0.35).toFixed(3))});`);

        // 2. Highlight ONLY the active component + its directly connected components as each one is explained!
        const slot = (duration - 3.2) / Math.max(1, groupComps.length);
        groupComps.forEach((gc, i) => {
          const at = Number(tStart(scene, 1.3 + i * slot).toFixed(3));
          const activeCid = gc.component_id;
          const activeNid = compToNode[activeCid];
          const connectedCids = new Set([activeCid]);
          connList.forEach((cn) => {
            if (cn.source_component_id === activeCid) connectedCids.add(cn.target_component_id);
            if (cn.target_component_id === activeCid) connectedCids.add(cn.source_component_id);
          });

          if (i > 0) {
            animLines.push(`tl.to('#${scene.scene_id}-gc-${i - 1}', { opacity: 0, duration: 0.25 }, ${at});`);
            animLines.push(`tl.fromTo('#${scene.scene_id}-gc-${i}', { opacity: 0, scale: 0.92, y: 14 }, { opacity: 1, scale: 1, y: 0, duration: 0.38, ease: 'back.out(1.5)', immediateRender: false }, ${at});`);
          }
          // Swap node highlights: active=amber glow, direct neighbors=teal focus, everything else=dimmed
          allNodeIds.forEach((nid) => {
            const cid = nodeToComp[nid];
            const elSel = `#${scene.scene_id}-d-node-${nid}`;
            if (nid === activeNid || (cid && cid === activeCid)) {
              animLines.push(`tl.to('${elSel}', { opacity: 1, duration: 0.28 }, ${at});`);
              animLines.push(`tl.to('${elSel} rect', { stroke: '#f59e0b', strokeWidth: 7, fill: '#fef3c7', duration: 0.28 }, ${at});`);
            } else if (cid && connectedCids.has(cid)) {
              animLines.push(`tl.to('${elSel}', { opacity: 0.95, duration: 0.28 }, ${at});`);
              animLines.push(`tl.to('${elSel} rect', { stroke: '#1a535c', strokeWidth: 5, fill: '#e6f4f1', duration: 0.28 }, ${at});`);
            } else {
              animLines.push(`tl.to('${elSel}', { opacity: 0.22, duration: 0.28 }, ${at});`);
              animLines.push(`tl.to('${elSel} rect', { stroke: '#64748b', strokeWidth: 2, fill: '#ffffff', duration: 0.28 }, ${at});`);
            }
          });
        });

        // 3. Clean zoom-out & hide thought bubble at the end
        if (duration > 8) {
          const closeAt = Number(tStart(scene, duration - 1.5).toFixed(3));
          animLines.push(`tl.to('#${scene.scene_id}-thought-wrap', { opacity: 0, x: 30, duration: 0.35 }, ${closeAt});`);
          animLines.push(`tl.to('#${scene.scene_id}-diag-box', { width: ${fullVp.width}, duration: 0.65, ease: 'power2.inOut' }, ${closeAt});`);
          animLines.push(`tl.to('#${scene.scene_id}-cam', { x: ${overviewFull.tx}, y: ${overviewFull.ty}, scale: ${overviewFull.scale}, duration: 0.85, ease: 'power2.inOut' }, ${closeAt});`);
        }
      } else {
        animLines.push(`tl.fromTo('#${scene.scene_id}-cam', { x: ${overviewFull.tx}, y: ${overviewFull.ty}, scale: ${overviewFull.scale} }, { x: ${camSplit.tx}, y: ${camSplit.ty}, scale: ${camSplit.scale}, duration: 0.9, ease: 'power2.inOut', immediateRender: false }, ${tStart(scene, 0.45)});`);
      }
    }
  } else if (t === 'user_flow') {
    const steps = (Array.isArray(scene.flow_steps) && scene.flow_steps.length ? scene.flow_steps : (scene.visual_elements || [])).slice(0, 5);
    const cols = Math.max(1, steps.length);
    bodyHtml = `
      <div style="position:absolute;left:540px;top:276px;width:1280px;display:flex;align-items:stretch;justify-content:space-between;gap:14px;">
        ${steps.map((st, i) => {
          const doodle = doodleRegistry ? doodleRegistry.resolve(st.doodle || st.label || st.content, st.label) : null;
          const img = doodle?.path ? `<img src="${escapeHtml(doodle.path)}" alt="${escapeHtml(st.label || st.content)}" style="width:70px;height:70px;" />` : '';
          const arrowHtml = i < cols - 1 ? `<div id="${scene.scene_id}-arr-${i}" style="display:flex;align-items:center;font-size:40px;font-weight:900;color:${DESIGN_TOKENS.colors.amber};opacity:0.25;">→</div>` : '';
          const valBadge = st.value_example
            ? `<div style="margin-top:6px;padding:4px 10px;border-radius:8px;background:${DESIGN_TOKENS.colors.tealSoft};border:2px solid ${DESIGN_TOKENS.colors.teal};font-family:${DESIGN_TOKENS.typography.monoFont};font-size:15px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(st.value_example)}</div>`
            : '';
          return `<div class="rs-card" id="${scene.scene_id}-step-${i}" style="flex:1;padding:24px 16px;text-align:center;min-height:285px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;opacity:0.22;background:#fffdf5;">
            <div style="font-size:14px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};letter-spacing:0.6px;">STEP ${String(i + 1).padStart(2, '0')}</div>
            ${img}
            <div style="font-size:25px;font-weight:800;color:${DESIGN_TOKENS.colors.ink};line-height:1.18;">${escapeHtml(st.label || st.content || '')}</div>
            ${st.description ? `<div style="font-size:17px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};line-height:1.25;">${escapeHtml(st.description)}</div>` : ''}
            ${valBadge}
          </div>${arrowHtml}`;
        }).join('')}
      </div>
      ${renderBeatStripHtml(scene.scene_id, beats)}`;

    // Activate steps across the actual narration duration (using beat timestamps when present)
    steps.forEach((_, i) => {
      const matchingBeat = beats.find((b) => Number(b?.target_step_index) === i);
      const at = matchingBeat
        ? beatAt(scene, matchingBeat, i, cols)
        : Number(tStart(scene, 0.35 + i * Math.max(1.2, (duration * 0.78) / cols)).toFixed(3));
      animLines.push(`tl.to('#${scene.scene_id}-step-${i}', { opacity: 1, y: -6, scale: 1.04, borderColor: '${DESIGN_TOKENS.colors.amber}', backgroundColor: '${DESIGN_TOKENS.colors.amberSoft}', duration: 0.4, ease: 'back.out(1.4)' }, ${at});`);
      if (i > 0) {
        animLines.push(`tl.to('#${scene.scene_id}-step-${i - 1}', { y: 0, scale: 1.0, borderColor: '${DESIGN_TOKENS.colors.ink}', backgroundColor: '#fffdf5', duration: 0.35 }, ${at});`);
        animLines.push(`tl.to('#${scene.scene_id}-arr-${i - 1}', { opacity: 1, duration: 0.3 }, ${at});`);
      }
    });
    appendBeatStripAnimations(animLines, scene, beats);
  } else if (t === 'code_walkthrough') {
    const snippet = scene.code_snippet;
    if (!snippet || !snippet.code) {
      warnings.push('No pinned source code excerpt provided; rendering explicit unavailable notice instead of fabricating code.');
      bodyHtml = `<div class="rs-card" style="position:absolute;left:160px;top:310px;width:1600px;padding:48px;text-align:center;font-size:28px;font-weight:700;color:${DESIGN_TOKENS.colors.inkMuted};">Source excerpt unavailable for this repository commit.</div>`;
    } else {
      const startLine = Number(snippet.start_line || 1);
      const hiLines = new Set(snippet.highlight_lines || []);
      const lines = String(snippet.code).replace(/\r\n/g, '\n').split('\n').slice(0, 20);
      const richBeats = beats.filter((b) => b && (b.title || b.detail || b.equation || (b.highlight_lines && b.highlight_lines.length)));
      const hasSidePanel = richBeats.length > 0;
      const codeWidth = hasSidePanel ? 1160 : 1760;

      bodyHtml = `
        <div class="rs-card" style="position:absolute;left:80px;top:228px;width:${codeWidth}px;min-height:560px;overflow:hidden;background:#fcfaf2;">
          <div style="padding:14px 26px;background:${DESIGN_TOKENS.colors.teal};color:#fff;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:20px;font-weight:700;display:flex;justify-content:space-between;">
            <span>${escapeHtml(snippet.path || 'source.py')}</span>
            <span style="opacity:0.85;">pinned commit: ${escapeHtml(String(snippet.commit_sha || 'verified').slice(0, 12))}</span>
          </div>
          <pre style="margin:0;padding:24px 26px;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:25px;line-height:1.58;overflow:hidden;">${lines.map((ln, idx) => {
            const num = startLine + idx;
            const hi = hiLines.has(num);
            return `<div id="${scene.scene_id}-line-${num}" class="rs-code-line" style="display:flex;gap:20px;padding:3px 12px;border-radius:6px;background:${hi ? DESIGN_TOKENS.colors.amberSoft : 'transparent'};border-left:5px solid ${hi ? DESIGN_TOKENS.colors.amber : 'transparent'};"><span style="color:#9ca3af;user-select:none;min-width:44px;text-align:right;">${num}</span><span>${highlightCodeLine(ln, snippet.language || 'python')}</span></div>`;
          }).join('')}</pre>
        </div>
        ${hasSidePanel ? `
          <div style="position:absolute;left:1272px;top:228px;width:568px;min-height:560px;display:flex;flex-direction:column;gap:18px;">
            ${richBeats.slice(0, 4).map((b, i) => `
              <div class="rs-card" id="${scene.scene_id}-note-${i}" style="padding:22px 24px;opacity:${i === 0 ? 1 : 0.28};background:${i === 0 ? DESIGN_TOKENS.colors.amberSoft : '#fffdf5'};border-left:8px solid ${i === 0 ? DESIGN_TOKENS.colors.amber : DESIGN_TOKENS.colors.teal};">
                <div style="font-size:15px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};text-transform:uppercase;">${escapeHtml(b.title || `Key Detail ${i + 1}`)}</div>
                <div style="font-size:22px;font-weight:700;color:${DESIGN_TOKENS.colors.ink};line-height:1.3;margin-top:6px;">${escapeHtml(b.detail || '')}</div>
                ${b.equation ? `<div style="margin-top:10px;display:inline-block;padding:6px 12px;border-radius:8px;background:#fff;border:2px solid ${DESIGN_TOKENS.colors.ink};font-family:${DESIGN_TOKENS.typography.monoFont};font-size:19px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(b.equation)}</div>` : ''}
              </div>`).join('')}
          </div>` : ''}`;

      animLines.push(`tl.fromTo('#${scene.scene_id}', { opacity: 0 }, { opacity: 1, duration: 0.35, immediateRender: false }, ${tStart(scene, 0)});`);

      // Progressive line highlights & side-note focus synchronized to narration beats
      richBeats.slice(0, 4).forEach((b, i) => {
        const at = beatAt(scene, b, i, richBeats.length);
        animLines.push(`tl.to('#${scene.scene_id}-note-${i}', { opacity: 1, backgroundColor: '${DESIGN_TOKENS.colors.amberSoft}', borderLeftColor: '${DESIGN_TOKENS.colors.amber}', scale: 1.02, duration: 0.35 }, ${at});`);
        if (i > 0) {
          animLines.push(`tl.to('#${scene.scene_id}-note-${i - 1}', { opacity: 0.55, backgroundColor: '#fffdf5', borderLeftColor: '${DESIGN_TOKENS.colors.teal}', scale: 1.0, duration: 0.3 }, ${at});`);
        }
        const activeLines = Array.isArray(b.highlight_lines) ? b.highlight_lines : [];
        if (activeLines.length) {
          const activeSet = new Set(activeLines.map(Number));
          lines.forEach((_, idx) => {
            const num = startLine + idx;
            const isHi = activeSet.has(num);
            animLines.push(`tl.to('#${scene.scene_id}-line-${num}', { backgroundColor: '${isHi ? DESIGN_TOKENS.colors.amberSoft : 'transparent'}', borderLeftColor: '${isHi ? DESIGN_TOKENS.colors.amber : 'transparent'}', opacity: ${isHi ? 1 : 0.48}, duration: 0.3 }, ${at});`);
          });
        }
      });
    }
  } else if (t === 'app_screenshot') {
    const shot = screenshotFixtures[scene.screenshot_id] || scene.screenshot;
    if (!shot || !shot.path) {
      warnings.push('Screenshot asset not captured yet (Playwright capture deferred or unavailable).');
      bodyHtml = `<div class="rs-card" style="position:absolute;left:540px;top:290px;width:1280px;height:520px;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:700;color:${DESIGN_TOKENS.colors.inkMuted};">Local test fixture placeholder — no deployed screenshot captured.</div>`;
    } else {
      const label = shot.is_fixture ? 'LOCAL TEST FIXTURE (Not a live deployment)' : escapeHtml(shot.final_url || shot.url || 'Captured Application');
      const regions = Array.isArray(shot.regions) ? shot.regions : [];
      const hiId = scene.highlight_region_id || (regions[0]?.region_id ?? null);
      const activeReg = regions.find((r) => r.region_id === hiId) || null;
      const overlayHtml = activeReg
        ? `<div id="${scene.scene_id}-region-hi" style="position:absolute;left:${(activeReg.norm_x * 100).toFixed(2)}%;top:${(activeReg.norm_y * 100).toFixed(2)}%;width:${(activeReg.norm_width * 100).toFixed(2)}%;height:${(activeReg.norm_height * 100).toFixed(2)}%;border:5px solid ${DESIGN_TOKENS.colors.amber};border-radius:10px;background:rgba(245,158,11,0.14);opacity:0;"></div>`
        : '';
      bodyHtml = `
        <div class="rs-card" style="position:absolute;left:540px;top:256px;width:1280px;overflow:hidden;">
          <div style="height:44px;background:${DESIGN_TOKENS.colors.surfaceMuted};border-bottom:4px solid ${DESIGN_TOKENS.colors.ink};display:flex;align-items:center;padding:0 18px;gap:10px;font-size:16px;font-weight:700;color:${DESIGN_TOKENS.colors.teal};">
            <span style="width:14px;height:14px;border-radius:50%;background:#f59e0b;border:2px solid #1e2022;"></span>
            <span style="width:14px;height:14px;border-radius:50%;background:#1a535c;border:2px solid #1e2022;"></span>
            <span style="margin-left:10px;">${label}</span>
          </div>
          <div style="position:relative;width:100%;height:500px;background:#fff;overflow:hidden;">
            <img id="${scene.scene_id}-shot-img" src="${escapeHtml(shot.path)}" alt="${escapeHtml(shot.alt || shot.page_title || 'Screenshot')}" style="width:100%;height:100%;object-fit:contain;display:block;" />
            ${overlayHtml}
          </div>
        </div>
        <div class="rs-version-note" style="left:540px;bottom:142px;">Deployment version status: ${escapeHtml(shot.deployment_version_status || 'unknown')} · ${shot.is_fixture ? 'Fixture' : 'Live capture'}</div>`;
      if (activeReg) {
        animLines.push(`tl.to('#${scene.scene_id}-region-hi', { opacity: 1, duration: 0.35, ease: 'power2.out' }, ${tStart(scene, 0.8)});`);
      }
    }
  }

  return {
    ok: true,
    errors: [],
    warnings,
    hideMascot,
    html: `<section class="rs-scene" id="${escapeHtml(scene.scene_id)}" data-template="${escapeHtml(t)}" style="position:absolute;inset:0;opacity:0;">\n${headerHtml}\n${bodyHtml}\n</section>`,
    script: animLines.join('\n'),
  };
}

function appendBeatStripAnimations(animLines, scene, beats) {
  const richBeats = (beats || []).filter((b) => b && (b.title || b.detail || b.equation));
  if (richBeats.length <= 1) return;
  richBeats.forEach((b, i) => {
    if (i === 0) return;
    const at = beatAt(scene, b, i, richBeats.length);
    animLines.push(`tl.to('#${scene.scene_id}-beat-card-${i - 1}', { opacity: 0, duration: 0.25 }, ${at});`);
    animLines.push(`tl.to('#${scene.scene_id}-beat-card-${i}', { opacity: 1, duration: 0.32 }, ${at});`);
  });
}
