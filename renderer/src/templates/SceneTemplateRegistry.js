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
import { narrationFocusCues, mergeFocusCues } from '../engine/NarrationFocus.js';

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

// Keep in sync with shot_validator.py; shared fixture tests both runtimes.
const PLACEHOLDER_RE = /^\s*(?:problem|solution|tbd|todo|placeholder|lorem ipsum|step\s*\d+|title|content|example)\s*$/i;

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
  if (beat?.resolved_time_seconds != null && Number.isFinite(Number(beat.resolved_time_seconds))) {
    const local = Math.max(0.1, Math.min(dur - 0.35, Number(beat.resolved_time_seconds)));
    return Number((base + local).toFixed(3));
  }
  if (beat?.start_offset_ratio != null && Number.isFinite(Number(beat.start_offset_ratio))) {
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
        <div class="rs-open-note rs-beat-annotation" id="${sceneId}-beat-card-${i}" style="position:absolute;inset:0;padding:18px 28px;display:flex;align-items:center;justify-content:space-between;gap:24px;opacity:${i === 0 ? 1 : 0};background:#fffdf5;border-left:10px solid ${DESIGN_TOKENS.colors.teal};">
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
    <div class="rs-brand-pill" data-layout-ignore>${escapeHtml(brandLabel)}</div>
    <div style="position:absolute;top:46px;left:${t==='diagram_overview'||t==='diagram_focus'?64:hideMascot?380:540}px;right:260px;">
      <span class="rs-scene-badge" data-layout-ignore>${escapeHtml(t.replace(/_/g, ' '))}</span>
      <h1 style="margin:10px 0 6px;font-size:${DESIGN_TOKENS.typography.sizes.headline}px;letter-spacing:-1.4px;font-weight:800;line-height:1.08;color:${DESIGN_TOKENS.colors.ink};">${title}</h1>
      <svg viewBox="0 0 540 28" width="540" height="22" fill="none" style="display:block;"><path d="${underlineD}" stroke="${DESIGN_TOKENS.colors.amber}" stroke-width="8" stroke-linecap="round"/></svg>
      ${subtitle ? `<p style="margin:4px 0 0;font-size:22px;font-weight:600;color:${DESIGN_TOKENS.colors.teal};">${subtitle}</p>` : ''}
    </div>`;

  let bodyHtml = '';
  const animLines = [];
  const focusCues=[];

  if (t === 'mascot_intro' || t === 'mascot_outro') {
    const bulletItems = (scene.visual_elements || []).slice(0, 3);
    const richBeats = beats.filter((b) => b && (b.title || b.detail || b.equation)).slice(0, 3);
    const rawCopy = String(scene.summary || scene.original_narration || '').trim();
    // The narrator says the long text. The whiteboard shows one readable opening thought.
    const words = rawCopy.split(/\s+/).filter(Boolean);
    const opening = words.slice(0, 25).join(' ') + (words.length > 25 ? '…' : '');
    const ideas = richBeats.length ? richBeats.map(b=>({title:b.title || '',detail:b.detail || '',equation:b.equation,doodle:b.doodle}))
      : bulletItems.map(b=>({title:b.content || '',detail:'',equation:null}));
    const useful = doodleRegistry?.resolve(scene.title + ' ' + (ideas[0]?.title || ''));
    const doodle = useful && !useful.isFallback ? useful : doodleRegistry?.resolve('code');
    const illustration = doodle?.path ? `<img id="${scene.scene_id}-hero-icon" src="${escapeHtml(doodle.path)}" alt="" style="width:204px;height:204px;object-fit:contain;transform:rotate(-8deg);opacity:0"/>` : '';
    bodyHtml = `
      <div id="${scene.scene_id}-hero" class="rs-open-hero" style="position:absolute;left:550px;top:245px;width:1060px;opacity:0;">
        <p style="margin:0;max-width:1060px;font-size:47px;font-weight:750;letter-spacing:-1.2px;line-height:1.23;color:${DESIGN_TOKENS.colors.ink};">${escapeHtml(opening)}</p>
        <svg id="${scene.scene_id}-hero-line" viewBox="0 0 440 26" width="440" height="26" fill="none" style="margin-top:22px;opacity:0"><path d="${sketchUnderlinePath(0,14,420,{seed:41})}" stroke="${DESIGN_TOKENS.colors.amber}" stroke-width="8" stroke-linecap="round"/></svg>
      </div>
      <div style="position:absolute;right:80px;top:300px;">${illustration}</div>
      ${ideas.length ? `<div style="position:absolute;left:550px;right:105px;top:590px;display:grid;grid-template-columns:repeat(${ideas.length},1fr);gap:42px;align-items:start;">
       ${ideas.map((idea,i)=> {
         const resolved = doodleRegistry?.resolve(idea.doodle || idea.title);
         const glyph = resolved && !resolved.isFallback ? `<img src="${escapeHtml(resolved.path)}" alt="" style="width:78px;height:78px;object-fit:contain;"/>` : `<svg viewBox="0 0 88 88" width="78" height="78" fill="none"><path d="M17 42 Q41 16 66 42 M17 42 Q44 68 66 42" stroke="${i===1?DESIGN_TOKENS.colors.amberDark:DESIGN_TOKENS.colors.teal}" stroke-width="6" stroke-linecap="round"/><circle cx="42" cy="42" r="8" fill="${i===1?DESIGN_TOKENS.colors.amber:DESIGN_TOKENS.colors.teal}"/></svg>`;
         return `<div id="${scene.scene_id}-concept-${i}" class="rs-open-note" style="opacity:0;min-width:0;padding-right:14px;">
           ${glyph}<div style="font-size:28px;font-weight:850;line-height:1.12;color:${i===1?DESIGN_TOKENS.colors.amberDark:DESIGN_TOKENS.colors.teal};margin-top:8px;">${escapeHtml(idea.title)}</div>
           ${idea.detail?`<p style="font-size:23px;line-height:1.34;margin:10px 0 0;color:${DESIGN_TOKENS.colors.ink};">${escapeHtml(idea.detail)}</p>`:''}
           ${idea.equation?`<div style="font-size:24px;color:${DESIGN_TOKENS.colors.amberDark};font-family:${DESIGN_TOKENS.typography.monoFont};margin-top:12px;font-weight:800;">${escapeHtml(idea.equation)}</div>`:''}
          </div>`;
       }).join('')}
      </div>`:''}`;
    animLines.push(`tl.fromTo('#${scene.scene_id}-hero',{opacity:0,y:24},{opacity:1,y:0,duration:0.7,ease:'power2.out',immediateRender:false},${tStart(scene,.15)});`);
    animLines.push(`tl.to('#${scene.scene_id}-hero-line',{opacity:1,duration:.4},${tStart(scene,.7)});`);
    if(illustration) animLines.push(`tl.fromTo('#${scene.scene_id}-hero-icon',{opacity:0,scale:.55,rotation:-18},{opacity:1,scale:1,rotation:-8,duration:.85,ease:'back.out(1.4)',immediateRender:false},${tStart(scene,.5)});`);
    ideas.forEach((_,i)=>{
      const at = richBeats[i] ? beatAt(scene,richBeats[i],i,ideas.length) : tStart(scene,duration*(.32+i*.17));
      animLines.push(`tl.fromTo('#${scene.scene_id}-concept-${i}',{opacity:0,y:24,scale:.94},{opacity:1,y:0,scale:1,duration:.55,ease:'back.out(1.2)',immediateRender:false},${at});`);
    });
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
        <div class="rs-open-note" id="${scene.scene_id}-problem" style="padding:32px 34px;background:${DESIGN_TOKENS.colors.dangerSoft};display:flex;flex-direction:column;gap:14px;">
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
        <div class="rs-open-note" id="${scene.scene_id}-solution" style="padding:32px 34px;background:${DESIGN_TOKENS.colors.successSoft};opacity:0;display:flex;flex-direction:column;gap:14px;">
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
    const shown = [...partitioned.core,...partitioned.supporting].slice(0, 6);
    if (partitioned.supporting.length > 0 && shown.length < 6) {
      warnings.push(`${partitioned.supporting.length} non-core (example/dev/test) technologies explicitly labelled.`);
    }
    const cols = Math.min(3, Math.max(1, shown.length));
    bodyHtml = `
      <div style="position:absolute;left:540px;top:262px;width:1280px;display:grid;grid-template-columns:repeat(${cols}, 1fr);gap:24px;">
        ${shown.map((tech, i) => {
          const logo = techRegistry ? techRegistry.resolve(tech.name) : { isFallback: true, initials: (tech.name || '?').slice(0, 2).toUpperCase(), hex: DESIGN_TOKENS.colors.teal };
          const iconHtml = logo.path
            ? `<img src="${escapeHtml(logo.path)}" alt="${escapeHtml(tech.name)}" style="width:92px;height:92px;object-fit:contain;" />`
            : `<div style="width:56px;height:56px;border-radius:14px;background:${DESIGN_TOKENS.colors.tealSoft};border:3px solid ${DESIGN_TOKENS.colors.ink};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:21px;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(logo.initials)}</div>`;
          const ctxLabel = tech.context === 'core_runtime' ? 'Core Runtime' : String(tech.context || 'Core').replace(/_/g, ' ');
          return `<div id="${scene.scene_id}-tech-${i}" style="padding:26px 20px;display:flex;flex-direction:column;gap:20px;opacity:.18;border-left:4px solid transparent;">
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
      <div style="position:absolute;left:540px;top:200px;font-size:20px;font-weight:800;color:#1a535c;">Implementation and supporting tools</div>`;

    shown.forEach((tech, i) => {
      const hit=beats.find(b=>b.target_id===tech.name || b.title===tech.name);
      const at = hit ? beatAt(scene,hit,i,shown.length) : Number((tStart(scene, 0.35 + i * Math.max(0.8, Math.min(4.0, (duration * 0.45) / Math.max(1, shown.length))))).toFixed(3));
      focusCues.push({id:tech.name,at:at-Number(scene.video_start_seconds||0),action:'highlight',x:540+(i%cols+.5)*(1280/cols),y:330+Math.floor(i/cols)*300});
      animLines.push(`tl.fromTo('#${scene.scene_id}-tech-${i}', { opacity: .18, y: 22, scale: 0.94 }, { opacity: 1, y: 0, scale: 1, duration: 0.45, ease: 'back.out(1.4)', immediateRender: false }, ${at});`);
      animLines.push(`tl.to('#${scene.scene_id}-tech-${i}', { borderColor: '${DESIGN_TOKENS.colors.amber}', duration: 0.25 }, ${at});`);
      if (i > 0) {
        animLines.push(`tl.to('#${scene.scene_id}-tech-${i - 1}', { borderColor: 'transparent', duration: 0.25 }, ${at});`);
      }
    });
    // Technology tiles have their own timed highlights; no beat-strip cards are rendered.
  } else if (t === 'diagram_overview' || t === 'diagram_focus') {
    // Full-width architecture stage. Component teaching notes live underneath
    // the map instead of shrinking the diagram into a tiny side panel.
    const groupComps=Array.isArray(scene.group_components)?scene.group_components:[];
    const hasNotes=t==='diagram_focus'&&groupComps.length>0;
    const vp={width:1792,height:hasNotes?570:704},leftX=64,topY=190;
    const prefix=`${scene.scene_id}-d`;
    const rendered=renderArchitectureDiagram(architectureArtifact||{components:[],mermaid_source:''},{idPrefix:prefix});
    warnings.push(...rendered.sanitization.warnings);
    const full=computeCameraTransform(rendered.layout,[],vp);
    const nodes=Object.values(rendered.layout.nodeBoxes||{});
    const byId=new Map(nodes.map(n=>[n.id,n]));
    const nodeId=cid=>rendered.mapping.compToNode[cid]||cid;
    const clean=x=>String(x||'').replace(/\s*[-\u2013\u2014]\s*evidence:[^)]+/g,'').replace(/\s+\)/g,')').trim();
    const brief=(v,limit)=>String(v||'').length>limit?String(v).slice(0,limit-1).replace(/\s+\S*$/,'')+'…':String(v||'');
    const notes=hasNotes?`<div id="${scene.scene_id}-notes" style="position:absolute;left:350px;top:790px;width:1506px;height:232px;border-top:3px solid #d97706;">
      ${groupComps.map((c,i)=>`<div id="${scene.scene_id}-gc-${i}" style="position:absolute;inset:0;padding:12px 14px;opacity:0;display:grid;grid-template-columns:1.35fr 1fr 1fr;gap:26px;">
        <div><div style="font-size:27px;font-weight:900;color:#1e2022;">${escapeHtml(c.name)}</div><div style="font-size:16px;font-weight:700;color:#1a535c;">${escapeHtml((c.source_paths||[])[0]||'External actor')}</div><div style="font-size:19px;line-height:1.27;color:#1e2022;margin-top:6px;">${escapeHtml(brief(c.description,340))}</div></div>
        <div><div style="font-size:16px;font-weight:900;color:#1a535c;text-transform:uppercase;">Receives from</div><div style="font-size:19px;line-height:1.25;">${escapeHtml(brief((c.called_from||[]).map(clean).join(' • ')||'No incoming connection shown',285))}</div></div>
        <div><div style="font-size:16px;font-weight:900;color:#1a535c;text-transform:uppercase;">Connects to</div><div style="font-size:19px;line-height:1.25;">${escapeHtml(brief((c.sends_data_to||[]).map(clean).join(' • ')||'No outgoing connection shown',285))}</div></div>
      </div>`).join('')}
      </div>`:'';
    bodyHtml=`<div id="${scene.scene_id}-diag-box" data-map-layout="full-width" style="position:absolute;left:${leftX}px;top:${topY}px;width:${vp.width}px;height:${vp.height}px;overflow:hidden;background:transparent;">
       <div id="${scene.scene_id}-cam" style="width:${rendered.layout.width}px;height:${rendered.layout.height}px;transform-origin:0 0;transform:translate(${full.tx}px,${full.ty}px) scale(${full.scale});">${rendered.svg}</div>
      </div>${notes}
      <div class="rs-version-note" style="left:350px;bottom:15px;">Architecture source: ${escapeHtml(architectureArtifact?.provider_name||'metadata')} · Revision: ${escapeHtml(rendered.versionStatus)}${rendered.isFallback?' (metadata fallback)':''}</div>`;
    function focus(id,at,edgeFrom=null,edgeTo=null,travel=false,edgeLabel=null){
      const nid=nodeId(id),box=byId.get(nid);
      if(!box||!/^[a-zA-Z0-9_.:-]+$/.test(nid))return;
      const related=new Set([nid]);
      for(const e of rendered.layout.edges){if(e.from===nid)related.add(e.to);if(e.to===nid)related.add(e.from);}
      const source=nodeId(edgeFrom),dest=nodeId(edgeTo||id);
      if(source&&byId.has(source))related.add(source);
      const activeGroup=box.groupId;
      for(const g of rendered.layout.groupBoxes){
        if(!/^[a-zA-Z0-9_.:-]+$/.test(g.id))continue;
        animLines.push(`tl.to('#${prefix}-group-${g.id} rect',{stroke:'${g.id===activeGroup?'#d97706':'#1a535c'}',strokeWidth:${g.id===activeGroup?4:2},duration:.25},${at});`);
      }
      // Small maps stay entirely visible; large architectures zoom to the active
      // node plus direct neighbors, respecting every requested node's bounds.
      const camera=rendered.isLargeDiagram?computeCameraTransform(rendered.layout,[...related],vp,{padding:60,maxScale:2,minScale:0}):full;
      if(rendered.isLargeDiagram)animLines.push(`tl.to('#${scene.scene_id}-cam',{x:${camera.tx},y:${camera.ty},scale:${camera.scale},duration:.7,ease:'power2.inOut'},${at});`);
      for(const n of nodes){
        if(!/^[a-zA-Z0-9_.:-]+$/.test(n.id))continue;
        const active=n.id===nid,near=related.has(n.id);
        animLines.push(`tl.to('#${prefix}-node-${n.id}',{opacity:${active||near?1:.6},duration:.22},${at});`);
        animLines.push(`tl.to('#${prefix}-node-${n.id} .rs-arch-node-shape',{stroke:'${active?'#d97706':near?'#1a535c':'#1e2022'}',strokeWidth:${active?6:near?4:2.8},fill:'${active?'#fef3c7':near?'#e3f1f2':'#fffdf5'}',duration:.22},${at});`);
      }
      rendered.layout.edges.forEach((e,i)=>{
        const exact=travel&&e.from===source&&e.to===dest&&(!edgeLabel||String(e.label||'').toLowerCase().includes(String(edgeLabel).toLowerCase()));
        const active=travel?exact:(e.from===nid||e.to===nid);
        animLines.push(`tl.to('#${prefix}-edge-${i}',{opacity:${active?1:.38},stroke:'${active?'#d97706':'#1a535c'}',strokeWidth:${active?5:2.6},duration:.25},${at});`);
        const p=rendered.edgePaths[i];if(!exact||!p)return;
        const pulseAt=Number((at+.16).toFixed(3)),pulseDur=.88;
        animLines.push(`tl.set('#${prefix}-pulse-${i}',{opacity:1,x:${p.start.x},y:${p.start.y}},${pulseAt});`);
        for(let k=1;k<=12;k++){const u=k/12,q=1-u;const x=q*q*p.start.x+2*q*u*p.control.x+u*u*p.end.x,y=q*q*p.start.y+2*q*u*p.control.y+u*u*p.end.y;
          animLines.push(`tl.to('#${prefix}-pulse-${i}',{x:${x.toFixed(2)},y:${y.toFixed(2)},duration:${(pulseDur/12).toFixed(4)},ease:'none'},${(pulseAt+(k-1)*pulseDur/12).toFixed(3)});`);}
        animLines.push(`tl.to('#${prefix}-pulse-${i}',{opacity:0,duration:.16},${(pulseAt+pulseDur).toFixed(3)});`);
      });
      focusCues.push({id,at:at-Number(scene.video_start_seconds||0),action:travel?'trace_edge':'highlight',x:leftX+camera.tx+box.cx*camera.scale,y:topY+camera.ty+box.cy*camera.scale});
    }
    if(t==='diagram_overview'){
      const explicit=beats.filter(b=>b.target_id&&byId.has(nodeId(b.target_id)));
      if(explicit.length){
        explicit.forEach((b,i)=>focus(b.target_id,beatAt(scene,b,i,explicit.length),b.properties?.edge_from,b.properties?.edge_to,b.action==='trace_edge',b.properties?.edge_label));
      }else{
        const cues=narrationFocusCues(nodes.map(n=>({id:n.id,label:n.label})),scene.subtitles||[],{duration});
        cues.forEach(c=>focus(c.id,tStart(scene,c.at)));
      }
    }else{
      const comps=groupComps.length?groupComps:(scene.focus_component_ids||[]).map(id=>({component_id:id,name:byId.get(nodeId(id))?.label||id}));
      comps.forEach((c,i)=>{
        const b=beats.find(b=>b.target_id===c.component_id);
        const inferred=narrationFocusCues([{id:c.component_id,label:c.name}],scene.subtitles||[],{duration});
        const at=b?beatAt(scene,b,i,comps.length):tStart(scene,inferred[0]?.at??.6+i*(duration-.9)/Math.max(1,comps.length));
        if(hasNotes){
          groupComps.forEach((_,j)=>animLines.push(`tl.to('#${scene.scene_id}-gc-${j}',{opacity:${i===j?1:0},duration:.25},${at});`));
        }
        focus(c.component_id,at);
      });
    }
  } else if (t === 'user_flow') {
    const steps = (Array.isArray(scene.flow_steps) && scene.flow_steps.length ? scene.flow_steps : (scene.visual_elements || [])).slice(0, 5);
    const cols = Math.max(1, steps.length);
    bodyHtml = `
      <div style="position:absolute;left:540px;top:276px;width:1280px;display:flex;align-items:stretch;justify-content:space-between;gap:14px;">
        ${steps.map((st, i) => {
          const doodle = doodleRegistry ? doodleRegistry.resolve(st.doodle || st.label || st.content, st.label) : null;
          const img = doodle?.path ? `<img src="${escapeHtml(doodle.path)}" alt="${escapeHtml(st.label || st.content)}" style="width:112px;height:112px;" />` : '';
          const arrowHtml = i < cols - 1 ? `<svg id="${scene.scene_id}-arr-${i}" width="46" height="36" viewBox="0 0 56 36" fill="none" style="align-self:center;flex-shrink:0;opacity:.26"><path d="M2 18 L48 18 M38 9 L49 18 L38 27" stroke="#d97706" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`: '';
          const valBadge = st.value_example
            ? `<div style="margin-top:6px;padding:4px 10px;background:#e6f4f1;border-radius:8px;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:15px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};">${escapeHtml(st.value_example)}</div>`
            : '';
          return `<div id="${scene.scene_id}-step-${i}" style="flex:1;padding:24px 18px;text-align:center;min-height:285px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;opacity:0.26;background:#fffdf5;border:3.5px solid ${DESIGN_TOKENS.colors.ink};border-radius:20px;box-shadow:5px 5px 0 rgba(30,32,34,0.12);position:relative;">
            <div id="${scene.scene_id}-step-focus-${i}" style="position:absolute;inset:-6px;border:5px dashed #d97706;border-radius:24px;opacity:0;pointer-events:none;"></div>
            <div style="font-size:14px;font-weight:800;color:${DESIGN_TOKENS.colors.teal};letter-spacing:0.6px;">STEP ${String(i + 1).padStart(2, '0')}</div>
            <div style="position:relative;width:116px;height:116px;display:grid;place-items:center;">
              ${img}
            </div>
            <div id="${scene.scene_id}-step-label-${i}" style="font-size:24px;font-weight:800;color:${DESIGN_TOKENS.colors.ink};line-height:1.18;">${escapeHtml(st.label || st.content || '')}</div>
            ${st.description ? `<div style="font-size:17px;font-weight:600;color:${DESIGN_TOKENS.colors.inkMuted};line-height:1.25;">${escapeHtml(st.description)}</div>` : ''}
            ${valBadge}
          </div>${arrowHtml}`;
        }).join('')}
      </div>
      ${renderBeatStripHtml(scene.scene_id, beats)}`;

    const explicit=beats.filter(b=>b.target_step_index!=null && Number.isInteger(Number(b.target_step_index)) && Number(b.target_step_index)<cols)
      .map((b,i)=>({id:String(b.target_step_index),at:beatAt(scene,b,i,beats.length)-Number(scene.video_start_seconds||0),action:'highlight'}));
    const inferred=narrationFocusCues(steps.map((s,i)=>({id:String(i),label:s.label||s.content,aliases:[s.value_example||'']})),scene.subtitles||[],{duration});
    const cues=mergeFocusCues(explicit,inferred,duration);
    if(!cues.length)steps.forEach((_,i)=>cues.push({id:String(i),at:.35+i*Math.max(.5,(duration*.77)/cols),origin:'sequence'}));
    const visited=new Set();
    for(const cue of cues){
      const i=Number(cue.id),at=tStart(scene,cue.at);
      if(i<0||i>=cols)continue;
      visited.add(i);
      steps.forEach((_,j)=>{
        animLines.push(`tl.to('#${scene.scene_id}-step-${j}',{opacity:${i===j?1:visited.has(j)?.76:.28},y:${i===j?-8:0},duration:.3},${at});`);
        animLines.push(`tl.to('#${scene.scene_id}-step-focus-${j}',{opacity:${i===j?1:0},duration:.3},${at});`);
        animLines.push(`tl.to('#${scene.scene_id}-step-label-${j}',{color:'${i===j?'#a14a06':'#1e2022'}',duration:.25},${at});`);
        if(j<cols-1&&visited.has(j)&&visited.has(j+1))animLines.push(`tl.to('#${scene.scene_id}-arr-${j}',{opacity:1,duration:.35},${at});`);
      });
      focusCues.push({...cue,action:'highlight',x:540+(i+.5)*1280/cols,y:425});
    }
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
      richBeats.forEach((b,i)=>{
        if(b.highlight_lines?.length){
          const line=Math.min(...b.highlight_lines);
          focusCues.push({id:`line-${line}`,at:beatAt(scene,b,i,richBeats.length)-Number(scene.video_start_seconds||0),action:'highlight_code_lines',x:850,y:285+Math.max(0,Math.min(15,line-startLine))*29});
        }
      });
      const codeWidth = hasSidePanel ? 1040 : 1440;
      const codeFont=Math.max(20,Math.min(30,Math.floor(560/(Math.max(8,lines.length)*1.4))));

      bodyHtml = `
        <div class="rs-card" style="position:absolute;left:380px;top:228px;width:${codeWidth}px;min-height:560px;overflow:hidden;background:#fcfaf2;">
          <div style="padding:14px 26px;background:${DESIGN_TOKENS.colors.teal};color:#fff;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:20px;font-weight:700;display:flex;justify-content:space-between;">
            <span>${escapeHtml(snippet.path || 'source.py')}</span>
            <span style="opacity:0.85;">pinned commit: ${escapeHtml(String(snippet.commit_sha || 'verified').slice(0, 12))}</span>
          </div>
          <pre style="margin:0;padding:24px 26px;font-family:${DESIGN_TOKENS.typography.monoFont};font-size:${codeFont}px;line-height:1.4;overflow:hidden;color:#1e2022;font-weight:600;">${lines.map((ln, idx) => {
            const num = startLine + idx;
            const hi = hiLines.has(num);
            return `<div id="${scene.scene_id}-line-${num}" class="rs-code-line" style="display:flex;gap:20px;padding:3px 12px;border-radius:6px;background:${hi ? DESIGN_TOKENS.colors.amberSoft : 'transparent'};border-left:5px solid ${hi ? DESIGN_TOKENS.colors.amber : 'transparent'};"><span style="color:#9ca3af;user-select:none;min-width:44px;text-align:right;">${num}</span><span style="white-space:pre-wrap;overflow-wrap:anywhere;min-width:0;">${highlightCodeLine(ln, snippet.language || 'python')}</span></div>`;
          }).join('')}</pre>
        </div>
        ${hasSidePanel ? `
          <div style="position:absolute;left:1450px;top:228px;width:400px;min-height:560px;display:flex;flex-direction:column;gap:18px;">
            ${richBeats.slice(0, 4).map((b, i) => `
              <div class="rs-open-note" id="${scene.scene_id}-note-${i}" style="padding:22px 24px;opacity:${i === 0 ? 1 : 0.28};background:${i === 0 ? DESIGN_TOKENS.colors.amberSoft : '#fffdf5'};border-left:8px solid ${i === 0 ? DESIGN_TOKENS.colors.amber : DESIGN_TOKENS.colors.teal};">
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
            animLines.push(`tl.to('#${scene.scene_id}-line-${num}', { backgroundColor: '${isHi ? DESIGN_TOKENS.colors.amberSoft : 'transparent'}', borderLeftColor: '${isHi ? DESIGN_TOKENS.colors.amber : 'transparent'}', opacity: ${isHi ? 1 : 0.76}, duration: 0.3 }, ${at});`);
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
    focusCues,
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
