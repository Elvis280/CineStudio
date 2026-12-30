/**
 * Dynamic HyperFrames Composition Builder (Milestone 6).
 * Consumes validated VideoStoryboard + compiled VideoTimeline + asset registries
 * + ArchitectureArtifact to generate deterministic multi-scene HTML compositions
 * with zero CDN requests and solid #stage background (HyperFrames lint clean).
 */

import path from 'node:path';
import { renderSceneTemplate, escapeHtml } from '../templates/SceneTemplateRegistry.js';
import { renderShot } from '../shots/ShotRenderer.js';
import { POSE_PRESETS } from '../character/StickmanAnimations.js';
import { STICKMAN_JOINTS, buildStickmanSvg } from '../character/StickmanRig.js';
import { solveArmIK } from '../character/StickmanIK.js';
import { presenterModeFor, planPresenterCues, expressionForCue, presenterPlacement } from './PresenterDirector.js';

import { resolveExpression, BROW_GROUPS } from '../character/StickmanExpressions.js';
import { STICKMAN_MOUTH_SHAPES, mapMouthState } from '../character/StickmanMouthController.js';

const inlineJson = (value) => JSON.stringify(value).replace(/</g, '\\u003c').replace(/>/g, '\\u003e').replace(/&/g, '\\u0026');

function buildStickmanPoseScript(poseName, at, duration = 0.42, overrides = {}) {
  const alias = {
    wave: 'present',
    celebrate: 'realize',
    signOff: 'present',
    sign_off: 'present',
    point: 'pointRight',
    point_right: 'pointRight',
    point_left: 'pointLeft',
    enter: 'present',
    exit: 'neutral',
  };
  const key = alias[poseName] || poseName;
  const pose = { ...(POSE_PRESETS[key] || POSE_PRESETS.explain), ...overrides };
  const joints = [
    ['upperBody', '#sm-upper-body', STICKMAN_JOINTS.hip],
    ['head', '#sm-head', STICKMAN_JOINTS.neck],
    ['armL', '#sm-arm-left-upper', STICKMAN_JOINTS.shoulderLeft],
    ['elbowL', '#sm-arm-left-forearm', STICKMAN_JOINTS.elbowLeft],
    ['armR', '#sm-arm-right-upper', STICKMAN_JOINTS.shoulderRight],
    ['elbowR', '#sm-arm-right-forearm', STICKMAN_JOINTS.elbowRight],
    ['legL', '#sm-leg-left-upper', STICKMAN_JOINTS.hip],
    ['kneeL', '#sm-leg-left-lower', STICKMAN_JOINTS.kneeLeft],
    ['legR', '#sm-leg-right-upper', STICKMAN_JOINTS.hip],
    ['kneeR', '#sm-leg-right-lower', STICKMAN_JOINTS.kneeRight],
  ];
  return joints
    .filter(([prop]) => pose[prop] !== undefined)
    .map(([prop, sel, p]) => `tl.to('${sel}', { rotation: ${pose[prop]}, svgOrigin: '${p.x} ${p.y}', duration: ${duration}, ease: 'power2.out' }, ${Number(at.toFixed(3))});`)
    .join('\n');
}

/** Create a continuous actor track. The SVG is mounted once; only its safe
 * rail position, gestures, and props change between adjacent scenes. */
function buildPresenterTrack(scene,start,duration,mode,focusCues,initial,first=false) {
  const sel='#rs-presenter',lines=[];
  if(mode==='hidden')return `tl.to('${sel}',{opacity:0,duration:.25},${start});`;
  const entry=presenterPlacement(mode,scene,{origin:'entry',pose:initial});
  const placement=mode==='map'?entry:{...entry,x:0};
  // Keep the same SVG mounted through cuts; don't animate a new in/out actor.
  const scale=mode==='rail'?.68:placement.scale;
  if(first)lines.push(`tl.set('${sel}',{opacity:1,scale:${scale},x:${placement.x},y:${placement.y},transformOrigin:'left bottom'},${start});`);
  else lines.push(`tl.to('${sel}',{opacity:1,scale:${scale},x:${placement.x},y:${placement.y},duration:.65,ease:'power2.inOut'},${start});`);
  lines.push(`// Entrance & initial gesture: ${initial}`);
  const cues=planPresenterCues({duration,beats:scene.visual_beats||[],focusCues,subtitles:scene.spoken_subtitles||scene.subtitles||[],initial});
  const props=['sm-prop-pointer','sm-prop-bulb','sm-prop-magnifier','sm-prop-wrench'];
  let previous=placement;
  for(let i=0;i<cues.length;i++){
    const cue=cues[i],at=Number((start+cue.at).toFixed(3)),focused=cue.origin==='focus';
    const dest=presenterPlacement(mode,scene,cue,i);
    if(mode==="map"&&!focused&&cue.origin!=="entry")dest.x=previous.x;
    const travel=Math.abs(dest.x-previous.x),walk=mode==='map'&&travel>80;
    const next=cues[i+1]?.at??duration;
    const moveDur=Math.min(walk?Math.min(1.45,.65+travel/800):.55,Math.max(.18,next-cue.at-.12));
    lines.push(`tl.to('${sel}',{x:${dest.x},y:${dest.y},scale:${dest.scale},duration:${moveDur},ease:'${walk?'power1.inOut':'sine.inOut'}'},${at});`);
    let pose=cue.pose,overrides={};
    if(cue.origin==='beat')lines.push(`// Beat gesture: ${pose}`);
    if(cue.origin==='idle-teaching')lines.push(`// Periodic teaching gesture: ${pose}`);
    if(focused)lines.push(`// Narration-targeted gesture: ${pose}`);
    const expression=resolveExpression(expressionForCue(cue,scene));
    let gazeX=expression.gazeX,gazeY=expression.gazeY;
    if(focused&&Number.isFinite(cue.x)&&Number.isFinite(cue.y)){
      const ratio=470*dest.scale/800,top=1080-34-705*dest.scale+dest.y;
      const targetX=(cue.x-34-dest.x)/ratio,targetY=(cue.y-top)/ratio;
      const side=targetX<400?'left':'right';
      const ik=solveArmIK(targetX,targetY,side);
      pose=side==='left'?'pointLeft':'pointRight';
      gazeX=Math.max(-8,Math.min(8,(targetX-400)/50));gazeY=Math.max(-8,Math.min(8,(targetY-350)/50));
      overrides={upperBody:0,head:cue.y<550?-7:4};
      if(side==='left')Object.assign(overrides,{armL:ik.shoulderRotation,elbowL:ik.elbowRotation});
      else Object.assign(overrides,{armR:ik.shoulderRotation,elbowR:ik.elbowRotation});
    }else overrides={head:expression.headTilt};
    if(mode==='main'&&dest.scale>1.4&&!focused)Object.assign(overrides,{armR:-6,elbowR:16,armL:-18,elbowL:-26});
    // Alternating walking strides during real cross-frame travel. Arms swing,
    // then the presenter settles into the targeted gesture on arrival.
    if(walk){
      const steps=Math.min(6,Math.max(2,Math.round(moveDur/.25))),stepDur=moveDur/steps,dir=dest.x>previous.x?1:-1;
      for(let k=0;k<steps;k++){
        const leg=(k%2?1:-1)*dir;
        lines.push(buildStickmanPoseScript('neutral',at+k*stepDur,stepDur*.86,{upperBody:3*dir,head:2*dir,legL:leg*22,legR:-leg*22,kneeL:leg>0?17:4,kneeR:leg<0?17:4,armL:-12+leg*24,armR:-12-leg*24,elbowL:-24,elbowR:18}));
      }
      lines.push(buildStickmanPoseScript(pose,at+moveDur,.26,overrides));
    }else if(i>0){
      lines.push(buildStickmanPoseScript(pose,at,.24,{...overrides,legL:i%2?9:-9,legR:i%2?-8:8,kneeL:6,kneeR:4}));
      lines.push(buildStickmanPoseScript(pose,at+.24,.28,overrides));
    }else lines.push(buildStickmanPoseScript(pose,at,.42,overrides));
    // Brow and conjugate eye movement are driven by acting intent, not a timer.
    for(const b of BROW_GROUPS)lines.push(`tl.set('#${b}',{opacity:${b==='sm-brow-'+expression.brow?1:0}},${at});`);
    for(const eye of ['sm-eye-left','sm-eye-right'])lines.push(`tl.to('#${eye}',{x:${gazeX.toFixed(2)},y:${gazeY.toFixed(2)},duration:.22,ease:'sine.out'},${at});`);
    const prop=(focused&&pose==='pointRight')||pose==='pointRight'||pose==='write'?'sm-prop-pointer':pose==='realize'?'sm-prop-bulb':pose==='think'?'sm-prop-magnifier':'';
    for(const pid of props)lines.push(`tl.set('#${pid}',{opacity:${pid===prop?1:0}},${at});`);
    previous=dest;
  }
  if(first){
    lines.push(`tl.to('#sm-motion-marks',{opacity:1,duration:.15},${(start+.15).toFixed(3)});`);
    lines.push(`tl.to('#sm-motion-marks',{opacity:0,duration:.3},${(start+1.5).toFixed(3)});`);
  }
  return lines.join('\n');
}

export function sanitizeOutputSlug(name) {
  return String(name || 'composition')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 64) || 'composition';
}

export function resolveSafeOutputPath(baseDir, fileName) {
  const raw = String(fileName || '');
  if (raw.includes('..') || raw.includes('/') || raw.includes('\\')) {
    throw new Error(`Unsafe output path rejected: ${raw}`);
  }
  const resolvedBase = path.resolve(baseDir);
  const safeName = sanitizeOutputSlug(path.parse(raw || 'index').name) + '.html';
  const candidate = path.resolve(resolvedBase, safeName);
  if (!candidate.startsWith(resolvedBase + path.sep) && candidate !== resolvedBase) {
    throw new Error(`Unsafe output path rejected: ${raw}`);
  }
  return candidate;
}

/**
 * Build a complete self-contained HyperFrames HTML composition from scene timeline records.
 */
export function buildCompositionHtml({
  compositionId = 'educational-showcase',
  title = 'RepoSketch Educational Showcase',
  scenes = [],
  totalDurationSeconds = 0,
  designTokensCss = '',
  brandLabel = 'RepoSketch',
  doodleRegistry = null,
  techRegistry = null,
  architectureArtifact = null,
  screenshotFixtures = {},
  audioSrc = null,
  audioStartSeconds = 0,
  audioDurationSeconds = 0,
  burnCaptions = false,
}) {
  let effectiveMascotMarkup = buildStickmanSvg();
  // Inject simple, clean procedural SVG teaching props inside #sm-prop-right (zero external assets)
  if (effectiveMascotMarkup.includes('id="sm-prop-right"')) {
    // Anchored directly inside #sm-hand-right palm center (608, 462)
    const propsSvg = `<g id="sm-prop-right" data-anchor="608 462" opacity="1">
      <g id="sm-prop-pointer" opacity="0">
        <line x1="600" y1="470" x2="736" y2="338" stroke="#1E2022" stroke-width="10" stroke-linecap="round"/>
        <circle cx="742" cy="332" r="13" fill="#f59e0b" stroke="#1E2022" stroke-width="5"/>
      </g>
      <g id="sm-prop-bulb" opacity="0" transform="translate(608, 462)">
        <rect x="-12" y="-32" width="24" height="20" rx="5" fill="#cbd5e1" stroke="#1E2022" stroke-width="6"/>
        <circle cx="0" cy="-62" r="32" fill="#fef08a" stroke="#1E2022" stroke-width="8"/>
        <line x1="0" y1="-108" x2="0" y2="-124" stroke="#f59e0b" stroke-width="7" stroke-linecap="round"/>
        <line x1="38" y1="-92" x2="50" y2="-104" stroke="#f59e0b" stroke-width="7" stroke-linecap="round"/>
        <line x1="-38" y1="-92" x2="-50" y2="-104" stroke="#f59e0b" stroke-width="7" stroke-linecap="round"/>
      </g>
      <g id="sm-prop-magnifier" opacity="0" transform="translate(608, 462)">
        <line x1="-6" y1="8" x2="34" y2="-40" stroke="#1E2022" stroke-width="12" stroke-linecap="round"/>
        <circle cx="54" cy="-66" r="32" fill="#e0f2fe" stroke="#1E2022" stroke-width="8"/>
      </g>
      <g id="sm-prop-wrench" opacity="0" transform="translate(608, 462)">
        <line x1="-8" y1="10" x2="56" y2="-56" stroke="#1a535c" stroke-width="13" stroke-linecap="round"/>
        <circle cx="64" cy="-64" r="20" fill="#e8f1f2" stroke="#1E2022" stroke-width="7"/>
        <rect x="58" y="-88" width="16" height="20" fill="#fffdf5"/>
      </g>
    </g>`;
    effectiveMascotMarkup = effectiveMascotMarkup.replace(
      '<g id="sm-prop-right" data-anchor="608 462" opacity="0"></g>',
      propsSvg
    );
  }
  const sceneHtmlBlocks = [];
  const sceneScripts = [];
  const allWarnings = [];
  const sceneManifest = [];
  const allSubs = [];
  const allMouthEvents=[];

  for (const scene of scenes) {
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,99}$/.test(scene.scene_id)) throw new Error('Invalid scene ID');
    const start = Number(scene.video_start_seconds || 0);
    const dur = Number(scene.duration_seconds || 0);
    const end = Number((start + dur).toFixed(3));
    for(const m of scene.mouth_events||[]){const at=Number(m.time_seconds??m.start_seconds??0);if(Number.isFinite(at)&&at>=0&&at<dur)allMouthEvents.push({at:start+at,state:m.state==='rest'&&['mascot_intro','mascot_outro'].includes(scene.template)?'smile':m.state,duration:Number(m.duration_seconds||0)});}

    // Dynamic Shot-Based Path (preferred when scene.shots is present)
    if (Array.isArray(scene.shots) && scene.shots.length > 0) {
      let shotCursor = start;
      const totalShots = scene.shots.length;
      scene.shots.forEach((rawShot, sIdx) => {
        const sDur = rawShot.duration_seconds != null && Number(rawShot.duration_seconds) > 0 && Number.isFinite(Number(rawShot.duration_seconds))
          ? Number(rawShot.duration_seconds)
          : Number((dur / totalShots).toFixed(3));
        const sStart = Number(shotCursor.toFixed(3));
        const sEnd = Number((sStart + sDur).toFixed(3));
        const shotSubtitles=(scene.spoken_subtitles||scene.subtitles||[]).filter(sub=>Number(sub.start_seconds||0)>=sStart-start && Number(sub.start_seconds||0)<sEnd-start)
          .map(sub=>({...sub,start_seconds:Number(sub.start_seconds||0)-(sStart-start),end_seconds:Number(sub.end_seconds||0)-(sStart-start)}));
        const shotObj = { ...rawShot, start_seconds: sStart, duration_seconds: sDur, subtitles:shotSubtitles };
        const renderedShot = renderShot(shotObj, { doodleRegistry, techRegistry, brandLabel });
        if (!renderedShot.ok) throw new Error("Shot failed to render");
        sceneHtmlBlocks.push(renderedShot.html);
        const charLine = buildPresenterTrack({...scene,visual_beats:[],subtitles:shotSubtitles},sStart,sDur,presenterModeFor(scene,rawShot),renderedShot.focusCues||[],rawShot.character?.gesture||'pointRight',sceneManifest.length===0&&sIdx===0)+'\n';
        sceneScripts.push(
          `// Shot: ${rawShot.shot_id} (${rawShot.layout}) [${sStart}s -> ${sEnd}s]\n` +
          `tl.set('#${rawShot.shot_id}', { opacity: 1 }, ${sStart});\n` +
          charLine +
          renderedShot.script + '\n' +
          (sEnd < totalDurationSeconds - 0.01 ? `tl.set('#${rawShot.shot_id}', { opacity: 0 }, ${sEnd});\n` : '')
        );
        shotCursor = sEnd;
      });
      sceneManifest.push({
        scene_id: scene.scene_id,
        template: scene.template || 'shots',
        shot_count: scene.shots.length,
        mouth_event_count:(scene.mouth_events||[]).length,
        start_seconds: start,
        end_seconds: end,
        duration_seconds: dur,
        hide_mascot: scene.shots.every(s=>presenterModeFor(scene,s)==='hidden'),
        presenter_mode: scene.shots.some(s=>presenterModeFor(scene,s)==='rail')?'rail':'main',
        warnings: [],
      });
      for (const sub of scene.subtitles || []) {
        allSubs.push({start: Number((start + Number(sub.start_seconds || 0)).toFixed(3)),
          end: Number((start + Number(sub.end_seconds || 0)).toFixed(3)), text: String(sub.text || '')});
      }
      continue;
    }

    const rendered = renderSceneTemplate({...scene,subtitles:scene.spoken_subtitles||scene.subtitles||[]}, {
      doodleRegistry,
      techRegistry,
      architectureArtifact,
      screenshotFixtures,
      brandLabel,
    });
    if (!rendered.ok) {
      throw new Error(`Scene '${scene.scene_id}' invalid: ${rendered.errors.join('; ')}`);
    }

    allWarnings.push(...rendered.warnings);
    sceneHtmlBlocks.push(rendered.html);

    const defaultPoseByTemplate = {mascot_intro:'present',problem_solution:'compare',tech_stack:'explain',diagram_overview:'present',diagram_focus:'pointRight',user_flow:'pointRight',code_walkthrough:'write',app_screenshot:'pointRight',mascot_outro:'realize'};
    const scenePose=scene.character?.gesture||scene.character?.action||defaultPoseByTemplate[scene.template]||'explain';
    const mode=presenterModeFor(scene);
    const track=buildPresenterTrack(scene,start,dur,mode,rendered.focusCues||[],scenePose,sceneManifest.length===0);
    sceneScripts.push(
      `// Scene: ${scene.scene_id} (${scene.template}) [${start}s -> ${end}s]\n` +
      `tl.set('#${scene.scene_id}', { opacity: 1 }, ${start});\n` +
      track + '\n' +
      rendered.script + '\n' +
      (end < totalDurationSeconds - 0.01 ? `tl.set('#${scene.scene_id}', { opacity: 0 }, ${end});\n` : '')
    );

    for (const sub of scene.subtitles || []) {
      allSubs.push({
        start: Number((start + Number(sub.start_seconds || 0)).toFixed(3)),
        end: Number((start + Number(sub.end_seconds || 0)).toFixed(3)),
        text: String(sub.text || ''),
        fullWidth: Boolean(rendered.hideMascot),
      });
    }

    sceneManifest.push({
      scene_id: scene.scene_id,
      template: scene.template,
      start_seconds: start,
      end_seconds: end,
      duration_seconds: dur,
      hide_mascot: mode==='hidden',
      presenter_mode:mode,
      mouth_event_count:(scene.mouth_events||[]).length,
      focus_count:(rendered.focusCues||[]).length,
      warnings: rendered.warnings,
    });
  }

  const totalDur = totalDurationSeconds > 0
    ? Number(totalDurationSeconds.toFixed(3))
    : Number(scenes.reduce((acc, s) => acc + Number(s.duration_seconds || 0), 0).toFixed(3));

  if(audioSrc&&(!/^[A-Za-z0-9][A-Za-z0-9_.\/-]*$/.test(audioSrc)||audioSrc.includes('..')||audioSrc.includes('//')))throw new Error('Unsafe local audio source');
  const audioTag = audioSrc
    ? `<audio id="narration-audio" src="${escapeHtml(audioSrc)}" data-start="${audioStartSeconds}" data-duration="${audioDurationSeconds}"></audio>`
    : '';

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>${escapeHtml(title)}</title>
  <script src="gsap.min.js"></script>
  <style>
${designTokensCss}
    #rs-presenter {
      position:absolute;left:34px;bottom:34px;width:470px;height:705px;z-index:8;
      transform-origin:left bottom;overflow:visible;pointer-events:none;
    }
    #rs-presenter #doodle-mascot, #rs-presenter #stickman-svg {
      position:absolute;left:0;bottom:0;width:100%;height:100%;overflow:visible;pointer-events:none;
      opacity:1;
    }
  </style>
</head>
<body>
  <div id="stage" class="rs-stage" data-composition-id="${sanitizeOutputSlug(compositionId)}" data-start="0" data-width="1920" data-height="1080" data-duration="${totalDur}" data-character-style="stickman">
    <div class="rs-bg-dot-grid"></div>
    ${audioTag}
    ${sceneHtmlBlocks.join('\n\n')}
    <div id="rs-presenter" aria-label="Persistent teaching mascot">${effectiveMascotMarkup}</div>
    ${burnCaptions ? '<div id="caption-bar" class="rs-caption-bar"></div>' : ''}
  </div>
  <script>
    const tl = gsap.timeline({ paused: true });
    const TOTAL = ${totalDur};
    const BURN_CAPTIONS = ${Boolean(burnCaptions)};
    const MOUTHS = ${JSON.stringify(STICKMAN_MOUTH_SHAPES.map(shape=>'sm-mouth-'+shape))};
    let previousMouth=null;
    function setMouth(id, at) {
      if(previousMouth===null)MOUTHS.forEach(m=>tl.set('#'+m,{opacity:m===id?1:0},at));
      else if(previousMouth!==id){tl.set('#'+previousMouth,{opacity:0},at);tl.set('#'+id,{opacity:1},at);}
      previousMouth=id;
    }
    function blink(at) {
      const openSel = '#sm-eyes-open';
      const closedSel = '#sm-eyes-closed';
      tl.set(openSel, { opacity: 0 }, at);
      tl.set(closedSel, { opacity: 1 }, at);
      tl.set(openSel, { opacity: 1 }, at + 0.13);
      tl.set(closedSel, { opacity: 0 }, at + 0.13);
    }

    // Lively idle breathing, gentle head nods & blinks
    const upperSel = '#sm-root';
    if (document.querySelector(upperSel)) {
      tl.to(upperSel, { scaleY: 1.012, svgOrigin: '400 1088', duration: 0.95, yoyo: true, repeat: Math.max(1, Math.floor(TOTAL / 0.95) - 1), ease: 'sine.inOut' }, 0.1);
    }
    for (let bt = 2.4, i=0; bt < TOTAL - 0.6; bt += [3.8,2.7,4.6,3.3][i++%4]) {
      blink(bt);
    }

    ${sceneScripts.join('\n')}

    // Speech timing drives lip-sync and subtle head nods (captions NOT burned in by default to avoid flicker)
    const subs = ${inlineJson(allSubs)};
    if (BURN_CAPTIONS) {
      for (const s of subs) {
        tl.set('#caption-bar', { textContent: s.text, opacity: 1, className: s.fullWidth ? 'rs-caption-bar full-width' : 'rs-caption-bar' }, s.start);
        tl.set('#caption-bar', { textContent: '', opacity: 0 }, Math.min(TOTAL, s.end + 0.12));
      }
    }

      // Measured Edge TTS word boundaries with estimated phonetic visemes.
      // Schedule actual mouth events across both shot and legacy scene paths,
      // including rest in silence; no fixed word-agnostic mouth cycle.
      const mouthEvents = ${inlineJson(allMouthEvents.map(e=>({...e,state:mapMouthState(e.state)})))};
      const shapeId=state=>'sm-mouth-'+state;
      setMouth(shapeId('rest'),0);
      if(mouthEvents.length){
        for(const e of mouthEvents)setMouth(shapeId(e.state),Math.max(0,Math.min(TOTAL-.01,e.at)));
        setMouth(shapeId('rest'),Math.max(0,TOTAL-.03));
      }else{
        // Legacy or hand-authored preview: estimate from each caption word
        // rather than blindly cycling through the same mouth shapes.
        for(const s of subs){
          const words=String(s.text||'').toLowerCase().match(/[a-z]+/g)||[];
          let at=s.start;const d=(s.end-s.start)/Math.max(1,words.length);
          words.forEach(w=>{
            const state=/^[mbp]/.test(w)?'closed':/[ou]/.test(w)?'rounded':/a/.test(w)?'wide_open':/[fv]/.test(w)?'teeth_visible':'small_open';
            setMouth(shapeId(state),at);
            if(state==='closed'&&d>.11)setMouth(shapeId('small_open'),at+d*.35);
            at+=d;
          });
          setMouth(shapeId('rest'),Math.min(TOTAL,s.end));
        }
      }

    window.__timelines = window.__timelines || {};
    window.__timelines['${sanitizeOutputSlug(compositionId)}'] = tl;
  </script>
</body>
</html>
`;

  return {
    html,
    manifest: {
      composition_id: sanitizeOutputSlug(compositionId),
      total_duration_seconds: totalDur,
      scene_count: sceneManifest.length,
      scenes: sceneManifest,
      warnings: allWarnings,
    },
  };
}
