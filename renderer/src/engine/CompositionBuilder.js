/**
 * Dynamic HyperFrames Composition Builder (Milestone 6).
 * Consumes validated VideoStoryboard + compiled VideoTimeline + asset registries
 * + ArchitectureArtifact to generate deterministic multi-scene HTML compositions
 * with zero CDN requests and solid #stage background (HyperFrames lint clean).
 */

import path from 'node:path';
import { renderSceneTemplate } from '../templates/SceneTemplateRegistry.js';
import { renderShot } from '../shots/ShotRenderer.js';
import { DEFAULT_CHARACTER_STYLE, resolveCharacterStyle, buildCharacterMarkup } from '../character/CharacterFactory.js';
import { POSE_PRESETS } from '../character/StickmanAnimations.js';
import { STICKMAN_JOINTS } from '../character/StickmanRig.js';

function buildStickmanPoseScript(poseName, at, duration = 0.42) {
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
  const pose = POSE_PRESETS[key] || POSE_PRESETS.explain;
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
  characterStyle = DEFAULT_CHARACTER_STYLE,
  mascotSvgMarkup = '',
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
  const resolvedStyle = resolveCharacterStyle(characterStyle);
  let effectiveMascotMarkup = mascotSvgMarkup || buildCharacterMarkup(resolvedStyle);
  // Inject simple, clean procedural SVG teaching props inside #sm-prop-right (zero external assets)
  if (resolvedStyle === 'stickman' && effectiveMascotMarkup.includes('id="sm-prop-right"')) {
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
  const activeCharSel = resolvedStyle === 'detailed_mascot' ? '#doodle-mascot' : '#stickman-svg';
  const sceneHtmlBlocks = [];
  const sceneScripts = [];
  const allWarnings = [];
  const sceneManifest = [];
  const allSubs = [];

  for (const scene of scenes) {
    const start = Number(scene.video_start_seconds || 0);
    const dur = Number(scene.duration_seconds || 0);
    const end = Number((start + dur).toFixed(3));

    // Dynamic Shot-Based Path (preferred when scene.shots is present)
    if (Array.isArray(scene.shots) && scene.shots.length > 0) {
      let shotCursor = start;
      const totalShots = scene.shots.length;
      scene.shots.forEach((rawShot, sIdx) => {
        const sDur = Number.isFinite(Number(rawShot.duration_seconds))
          ? Number(rawShot.duration_seconds)
          : Number((dur / totalShots).toFixed(3));
        const sStart = Number(shotCursor.toFixed(3));
        const sEnd = Number((sStart + sDur).toFixed(3));
        const shotObj = { ...rawShot, start_seconds: sStart, duration_seconds: sDur };
        const renderedShot = renderShot(shotObj, { doodleRegistry, techRegistry, brandLabel });
        sceneHtmlBlocks.push(renderedShot.html);
        const charLine = renderedShot.hideMascot
          ? `tl.to('${activeCharSel}', { opacity: 0, duration: 0.25 }, ${sStart});\n`
          : `tl.to('${activeCharSel}', { opacity: 1, duration: 0.25 }, ${sStart});\n` +
            buildStickmanPoseScript(rawShot.character?.gesture || 'present', sStart + 0.1, 0.4) + '\n';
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
        start_seconds: start,
        end_seconds: end,
        duration_seconds: dur,
        hide_mascot: scene.shots.every((s) => !s.character?.visible),
        warnings: [],
      });
      continue;
    }

    const rendered = renderSceneTemplate(scene, {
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

    const gestureLines = [];
    if (resolvedStyle === 'stickman' && !rendered.hideMascot) {
      const defaultPoseByTemplate = {
        mascot_intro: 'present',
        problem_solution: 'compare',
        tech_stack: 'pointRight',
        diagram_overview: 'present',
        diagram_focus: 'pointRight',
        user_flow: 'pointRight',
        code_walkthrough: 'write',
        app_screenshot: 'pointRight',
        mascot_outro: 'realize',
      };
      const scenePose = scene.character?.gesture || scene.character?.action || defaultPoseByTemplate[scene.template] || 'explain';
      gestureLines.push(`// Entrance & initial gesture: ${scenePose}`);
      gestureLines.push(`tl.fromTo('${activeCharSel}', { x: -30, opacity: 0 }, { x: 0, opacity: 1, duration: 0.42, ease: 'power2.out', immediateRender: false }, ${start});`);
      gestureLines.push(buildStickmanPoseScript(scenePose, start + 0.12, 0.45));
      // Switch teaching prop cleanly for this scene
      const propMap = {
        mascot_intro: 'sm-prop-pointer',
        problem_solution: 'sm-prop-magnifier',
        tech_stack: 'sm-prop-wrench',
        user_flow: 'sm-prop-pointer',
        app_screenshot: 'sm-prop-magnifier',
        mascot_outro: 'sm-prop-bulb',
      };
      const activeProp = propMap[scene.template] || 'sm-prop-pointer';
      ['sm-prop-pointer', 'sm-prop-bulb', 'sm-prop-magnifier', 'sm-prop-wrench'].forEach((pid) => {
        gestureLines.push(`tl.set('#${pid}', { opacity: ${pid === activeProp ? 1 : 0} }, ${start});`);
      });

      // Flash the 3 wave motion lines briefly ONLY during intro/outro wave entrance
      if (scene.template === 'mascot_intro' || scene.template === 'mascot_outro') {
        gestureLines.push(`tl.to('#sm-motion-marks', { opacity: 1, duration: 0.15 }, ${(start + 0.15).toFixed(3)});`);
        gestureLines.push(`tl.to('#sm-motion-marks', { opacity: 0, duration: 0.25 }, ${(start + 1.55).toFixed(3)});`);
      } else {
        gestureLines.push(`tl.set('#sm-motion-marks', { opacity: 0 }, ${start});`);
      }
      // Subtle lively walk/sway motion so the mascot feels active instead of planted in one spot
      const swayStops = Math.max(1, Math.floor((dur - 1.0) / 3.2));
      for (let sw = 0; sw < swayStops; sw++) {
        const sat = Number((start + 1.2 + sw * 3.2).toFixed(3));
        const targetX = sw % 2 === 0 ? 18 : -14;
        const targetY = sw % 2 === 0 ? -8 : 0;
        gestureLines.push(`tl.to('${activeCharSel}', { x: ${targetX}, y: ${targetY}, duration: 1.4, ease: 'sine.inOut' }, ${sat});`);
      }
      const gestureCycle = scene.template === 'mascot_intro'
        ? ['present', 'pointRight', 'explain', 'emphasize', 'realize']
        : (scene.template === 'mascot_outro'
          ? ['realize', 'explain', 'present', 'emphasize']
          : ['explain', 'pointRight', 'compare', 'think', 'emphasize', 'present', 'shrug']);
      const beats = Array.isArray(scene.visual_beats) ? scene.visual_beats : [];
      if (beats.length > 0) {
        beats.forEach((b, bi) => {
          const gName = b?.character_gesture || gestureCycle[bi % gestureCycle.length];
          let localAt = Number.isFinite(Number(b?.resolved_time_seconds))
            ? Number(b.resolved_time_seconds)
            : (Number.isFinite(Number(b?.start_offset_ratio)) ? dur * Number(b.start_offset_ratio) : (dur * (bi + 0.22)) / Math.max(1, beats.length));
          localAt = Math.max(0.45, Math.min(dur - 0.5, localAt));
          gestureLines.push(`// Beat gesture: ${gName} (${b?.beat_id || bi})`);
          gestureLines.push(buildStickmanPoseScript(gName, start + localAt, 0.42));
        });
      }
      // Fill any long silent/static stretches (> 4.2s) with natural pose changes
      let gIdx = 0;
      for (let gt = 4.2; gt < dur - 1.2; gt += 4.2) {
        const gName = gestureCycle[gIdx % gestureCycle.length];
        gestureLines.push(`// Periodic teaching gesture: ${gName}`);
        gestureLines.push(buildStickmanPoseScript(gName, start + gt, 0.48));
        gIdx += 1;
      }
    }

    sceneScripts.push(
      `// Scene: ${scene.scene_id} (${scene.template}) [${start}s -> ${end}s]\n` +
      `tl.set('#${scene.scene_id}', { opacity: 1 }, ${start});\n` +
      (rendered.hideMascot
        ? `tl.to('${activeCharSel}', { opacity: 0, duration: 0.25 }, ${start});\n`
        : `tl.to('${activeCharSel}', { opacity: 1, duration: 0.25 }, ${start});\n`) +
      (gestureLines.length ? gestureLines.join('\n') + '\n' : '') +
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
      hide_mascot: rendered.hideMascot,
      warnings: rendered.warnings,
    });
  }

  const totalDur = totalDurationSeconds > 0
    ? Number(totalDurationSeconds.toFixed(3))
    : Number(scenes.reduce((acc, s) => acc + Number(s.duration_seconds || 0), 0).toFixed(3));

  const audioTag = audioSrc
    ? `<audio id="narration-audio" src="${audioSrc}" data-start="${audioStartSeconds}" data-duration="${audioDurationSeconds}"></audio>`
    : '';

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>${title}</title>
  <script src="gsap.min.js"></script>
  <style>
${designTokensCss}
    #doodle-mascot, #stickman-svg {
      position: absolute;
      left: 34px;
      bottom: 34px;
      width: 470px;
      height: 705px;
      overflow: visible;
      pointer-events: none;
    }
  </style>
</head>
<body>
  <div id="stage" class="rs-stage" data-composition-id="${sanitizeOutputSlug(compositionId)}" data-start="0" data-width="1920" data-height="1080" data-duration="${totalDur}" data-character-style="${resolvedStyle}">
    <div class="rs-bg-dot-grid"></div>
    ${audioTag}
    ${sceneHtmlBlocks.join('\n\n')}
    ${effectiveMascotMarkup}
    ${burnCaptions ? '<div id="caption-bar" class="rs-caption-bar"></div>' : ''}
  </div>
  <script>
    const tl = gsap.timeline({ paused: true });
    const TOTAL = ${totalDur};
    const BURN_CAPTIONS = ${Boolean(burnCaptions)};
    const MOUTHS = ${resolvedStyle === 'detailed_mascot'
      ? "['mouth-smile', 'mouth-neutral', 'mouth-closed-smile', 'mouth-wide-open', 'mouth-talking']"
      : "['sm-mouth-smile', 'sm-mouth-rest', 'sm-mouth-closed', 'sm-mouth-small_open', 'sm-mouth-wide_open', 'sm-mouth-rounded']"};
    function setMouth(id, at) {
      MOUTHS.forEach((m) => tl.set('#' + m, { opacity: m === id ? 1 : 0 }, at));
    }
    function blink(at) {
      const openSel = '${resolvedStyle === 'detailed_mascot' ? '#eyes-open' : '#sm-eyes-open'}';
      const closedSel = '${resolvedStyle === 'detailed_mascot' ? '#eyes-closed' : '#sm-eyes-closed'}';
      tl.set(openSel, { opacity: 0 }, at);
      tl.set(closedSel, { opacity: 1 }, at);
      tl.set(openSel, { opacity: 1 }, at + 0.13);
      tl.set(closedSel, { opacity: 0 }, at + 0.13);
    }

    // Lively idle breathing, gentle head nods & blinks
    const upperSel = '${resolvedStyle === 'detailed_mascot' ? '#rig-upper-body' : '#sm-upper-body'}';
    if (document.querySelector(upperSel)) {
      tl.to(upperSel, { scaleY: 1.018, y: -5, svgOrigin: '400 742', duration: 0.95, yoyo: true, repeat: Math.max(1, Math.floor(TOTAL / 0.95) - 1), ease: 'sine.inOut' }, 0.1);
    }
    for (let bt = 2.4; bt < TOTAL - 0.6; bt += 3.2) {
      blink(bt);
    }

    ${sceneScripts.join('\n')}

    // Speech timing drives lip-sync and subtle head nods (captions NOT burned in by default to avoid flicker)
    const subs = ${JSON.stringify(allSubs)};
    if (BURN_CAPTIONS) {
      for (const s of subs) {
        tl.set('#caption-bar', { textContent: s.text, opacity: 1, className: s.fullWidth ? 'rs-caption-bar full-width' : 'rs-caption-bar' }, s.start);
        tl.set('#caption-bar', { textContent: '', opacity: 0 }, Math.min(TOTAL, s.end + 0.12));
      }
    }

      // Deterministic speaking mouth cycle + expressive eyebrow shifts during speech
      // (Falls back to gentle periodic movement if preview has no subtitle array)
      const activeMouthSpans = ${JSON.stringify(allSubs)};
      const mouthCycle = ${resolvedStyle === 'detailed_mascot'
        ? "['mouth-talking', 'mouth-closed-smile', 'mouth-wide-open', 'mouth-neutral']"
        : "['sm-mouth-rounded', 'sm-mouth-small_open', 'sm-mouth-wide_open', 'sm-mouth-closed']"};
      const browIds = ['sm-brow-neutral', 'sm-brow-raised', 'sm-brow-thinking', 'sm-brow-focused'];
      function setBrow(id, at) {
        if ('${resolvedStyle}' !== 'stickman') return;
        browIds.forEach((b) => tl.set('#' + b, { opacity: b === id ? 1 : 0 }, at));
      }
      for (const s of activeMouthSpans) {
        let mt = s.start;
        let k = 0;
        while (mt < s.end - 0.08) {
          setMouth(mouthCycle[k % mouthCycle.length], Number(mt.toFixed(3)));
          mt += 0.18;
          k += 1;
        }
        setMouth('${resolvedStyle === 'detailed_mascot' ? 'mouth-smile' : 'sm-mouth-smile'}', Number(Math.min(TOTAL, s.end + 0.08).toFixed(3)));
      }
      // Subtle expressive brow shifts across the timeline
      let bi = 0;
      for (let bTime = 2.2; bTime < TOTAL - 1.0; bTime += 4.5) {
        setBrow(browIds[bi % browIds.length], Number(bTime.toFixed(3)));
        bi += 1;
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
