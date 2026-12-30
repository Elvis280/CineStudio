/**
 * Procedural SVG Stickman Rig Definition & Builder (Milestone 6.1).
 * Matches the user's supplied black-and-white hand-drawn stickman reference:
 * messy diagonal-hatched hair, round head, oval eyes, expressive eyebrows,
 * minimal mouth, thin stick body, rounded oval hands, oval shoes, motion marks,
 * and diagonal pencil-hatch ground shadow.
 *
 * Normalized viewBox: 0 0 800 1200. Zero embedded raster images.
 */

export const STICKMAN_VIEWBOX = Object.freeze({ width: 800, height: 1200 });

export const STICKMAN_JOINTS = Object.freeze({
  root: { x: 400, y: 1088 },
  groundShadow: { x: 400, y: 1094 },
  hip: { x: 400, y: 742 },
  neck: { x: 400, y: 488 },
  headCenter: { x: 400, y: 355 },
  eyeLeft: { x: 366, y: 344 },
  eyeRight: { x: 446, y: 344 },
  mouth: { x: 405, y: 422 },
  shoulderLeft: { x: 400, y: 506 },
  elbowLeft: { x: 326, y: 616 },
  wristLeft: { x: 258, y: 726 },
  shoulderRight: { x: 400, y: 506 },
  elbowRight: { x: 508, y: 594 },
  wristRight: { x: 590, y: 486 },
  kneeLeft: { x: 352, y: 902 },
  ankleLeft: { x: 304, y: 1054 },
  kneeRight: { x: 446, y: 902 },
  ankleRight: { x: 488, y: 1054 },
  propLeft: { x: 242, y: 756 },
  propRight: { x: 608, y: 462 },
});

function dist(a, b) {
  return Number(Math.hypot(b.x - a.x, b.y - a.y).toFixed(2));
}

export const STICKMAN_LIMB_LENGTHS = Object.freeze({
  torso: dist(STICKMAN_JOINTS.hip, STICKMAN_JOINTS.neck),
  leftUpperArm: dist(STICKMAN_JOINTS.shoulderLeft, STICKMAN_JOINTS.elbowLeft),
  leftForearm: dist(STICKMAN_JOINTS.elbowLeft, STICKMAN_JOINTS.wristLeft),
  rightUpperArm: dist(STICKMAN_JOINTS.shoulderRight, STICKMAN_JOINTS.elbowRight),
  rightForearm: dist(STICKMAN_JOINTS.elbowRight, STICKMAN_JOINTS.wristRight),
  leftThigh: dist(STICKMAN_JOINTS.hip, STICKMAN_JOINTS.kneeLeft),
  leftShin: dist(STICKMAN_JOINTS.kneeLeft, STICKMAN_JOINTS.ankleLeft),
  rightThigh: dist(STICKMAN_JOINTS.hip, STICKMAN_JOINTS.kneeRight),
  rightShin: dist(STICKMAN_JOINTS.kneeRight, STICKMAN_JOINTS.ankleRight),
});

export function pivotStr(jointName) {
  const j = STICKMAN_JOINTS[jointName];
  if (!j) throw new Error(`Unknown stickman joint: ${jointName}`);
  return `${j.x} ${j.y}`;
}

export const STICKMAN_REQUIRED_GROUPS = Object.freeze([
  'sm-root',
  'sm-shadow',
  'sm-legs',
  'sm-leg-left-upper',
  'sm-leg-left-lower',
  'sm-foot-left',
  'sm-leg-right-upper',
  'sm-leg-right-lower',
  'sm-foot-right',
  'sm-upper-body',
  'sm-torso',
  'sm-arm-left-upper',
  'sm-arm-left-forearm',
  'sm-hand-left',
  'sm-prop-left',
  'sm-arm-right-upper',
  'sm-arm-right-forearm',
  'sm-hand-right',
  'sm-prop-right',
  'sm-motion-marks',
  'sm-head',
  'sm-hair',
  'sm-eyes',
  'sm-eyebrows',
  'sm-mouths',
]);

/**
 * Generate the complete procedural SVG markup for the hand-drawn stickman.
 * CSS has zero CDATA blocks so HyperFrames CSS linter passes with 0 errors.
 * @param {Object} [opts]
 * @param {string} [opts.idPrefix=''] - Prefix when multiple stickmen are mounted
 * @param {string} [opts.svgId='stickman-svg']
 */
export function buildStickmanSvg({ idPrefix = '', svgId = 'stickman-svg', className = 'rs-stickman' } = {}) {
  const p = (id) => `${idPrefix}${id}`;
  const patId = p('sm-hair-hatch');
  const J = STICKMAN_JOINTS;

  return `<svg xmlns="http://www.w3.org/2000/svg" id="${svgId}" class="${className}" viewBox="0 0 800 1200" width="800" height="1200" fill="none" overflow="visible" data-layout-allow-overflow="true" data-character-style="stickman">
  <title>RepoSketch Procedural Stickman</title>
  <defs>
    <pattern id="${patId}" width="20" height="20" patternUnits="userSpaceOnUse" patternTransform="rotate(40)">
      <rect width="20" height="20" fill="#FFFFFF" />
      <path d="M-2 6 C6 5, 14 7, 22 6" stroke="#1E2022" stroke-width="6.4" stroke-linecap="round" fill="none" />
      <path d="M-2 16 C6 15, 14 17, 22 16" stroke="#2D3033" stroke-width="3.2" stroke-linecap="round" opacity="0.65" fill="none" />
    </pattern>
  </defs>

  <g id="${p('sm-shadow')}" data-pivot="${pivotStr('groundShadow')}">
    <path stroke="#6C7075" stroke-width="8" stroke-linecap="round" opacity="0.72"
      d="M172 1106 L224 1084 M206 1110 L272 1082 M248 1112 L322 1080 M296 1112 L374 1078 M346 1112 L422 1080 M398 1112 L468 1082 M448 1110 L516 1082 M496 1108 L560 1082 M542 1106 L598 1084 M582 1102 L624 1088" />
  </g>

  <g id="${p('sm-root')}" data-pivot="${pivotStr('root')}">
    <g id="${p('sm-legs')}" data-pivot="${pivotStr('hip')}">
      <g id="${p('sm-leg-left-upper')}" data-pivot="${pivotStr('hip')}">
        <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.hip.x} ${J.hip.y} L${J.kneeLeft.x} ${J.kneeLeft.y}" />
        <g id="${p('sm-leg-left-lower')}" data-pivot="${pivotStr('kneeLeft')}">
          <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.kneeLeft.x} ${J.kneeLeft.y} L${J.ankleLeft.x} ${J.ankleLeft.y}" />
          <g id="${p('sm-foot-left')}" data-pivot="${pivotStr('ankleLeft')}">
            <ellipse cx="272" cy="1064" rx="58" ry="30" transform="rotate(-10 272 1064)" fill="#FFFFFF" stroke="#1E2022" stroke-width="14" />
          </g>
        </g>
      </g>
      <g id="${p('sm-leg-right-upper')}" data-pivot="${pivotStr('hip')}">
        <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.hip.x} ${J.hip.y} L${J.kneeRight.x} ${J.kneeRight.y}" />
        <g id="${p('sm-leg-right-lower')}" data-pivot="${pivotStr('kneeRight')}">
          <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.kneeRight.x} ${J.kneeRight.y} L${J.ankleRight.x} ${J.ankleRight.y}" />
          <g id="${p('sm-foot-right')}" data-pivot="${pivotStr('ankleRight')}">
            <ellipse cx="520" cy="1064" rx="58" ry="30" transform="rotate(8 520 1064)" fill="#FFFFFF" stroke="#1E2022" stroke-width="14" />
          </g>
        </g>
      </g>
    </g>

    <g id="${p('sm-upper-body')}" data-pivot="${pivotStr('hip')}">
      <g id="${p('sm-torso')}" data-pivot="${pivotStr('hip')}">
        <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M400 742 C398 662, 398 584, 400 488" />
      </g>

      <g id="${p('sm-arm-left-upper')}" data-pivot="${pivotStr('shoulderLeft')}">
        <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.shoulderLeft.x} ${J.shoulderLeft.y} L${J.elbowLeft.x} ${J.elbowLeft.y}" />
        <g id="${p('sm-arm-left-forearm')}" data-pivot="${pivotStr('elbowLeft')}">
          <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.elbowLeft.x} ${J.elbowLeft.y} L${J.wristLeft.x} ${J.wristLeft.y}" />
          <g id="${p('sm-hand-left')}" data-pivot="${pivotStr('wristLeft')}">
            <ellipse cx="242" cy="756" rx="30" ry="38" transform="rotate(28 242 756)" fill="#FFFFFF" stroke="#1E2022" stroke-width="14" />
            <g id="${p('sm-prop-left')}" data-anchor="${pivotStr('propLeft')}" opacity="0"></g>
          </g>
        </g>
      </g>

      <g id="${p('sm-arm-right-upper')}" data-pivot="${pivotStr('shoulderRight')}">
        <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.shoulderRight.x} ${J.shoulderRight.y} L${J.elbowRight.x} ${J.elbowRight.y}" />
        <g id="${p('sm-arm-right-forearm')}" data-pivot="${pivotStr('elbowRight')}">
          <path stroke="#1E2022" stroke-width="17" stroke-linecap="round" d="M${J.elbowRight.x} ${J.elbowRight.y} L${J.wristRight.x} ${J.wristRight.y}" />
          <g id="${p('sm-hand-right')}" data-pivot="${pivotStr('wristRight')}">
            <ellipse cx="608" cy="462" rx="36" ry="30" transform="rotate(-38 608 462)" fill="#FFFFFF" stroke="#1E2022" stroke-width="14" />
            <g id="${p('sm-prop-right')}" data-anchor="${pivotStr('propRight')}" opacity="0"></g>
          </g>
          <g id="${p('sm-motion-marks')}" data-pivot="626 424" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M624 388 L646 346 M652 406 L690 380 M668 434 L708 428" />
          </g>
        </g>
      </g>

      <g id="${p('sm-head')}" data-pivot="${pivotStr('neck')}">
        <circle cx="268" cy="376" r="34" fill="#FFFFFF" stroke="#1E2022" stroke-width="15" />
        <circle cx="530" cy="364" r="32" fill="#FFFFFF" stroke="#1E2022" stroke-width="15" />
        <circle cx="400" cy="355" r="134" fill="#FFFFFF" stroke="#1E2022" stroke-width="15" />

        <g id="${p('sm-hair')}">
          <path fill="#FFFFFF" d="M350 202 C382 192, 424 192, 454 218 L452 248 C418 230, 382 228, 350 240 Z" />
          <path fill="url(#${patId})" stroke="#1E2022" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"
            d="M276 346 C258 332, 232 320, 218 294 C236 290, 248 286, 258 278 C224 282, 198 274, 184 258 C204 244, 222 232, 236 218 C204 222, 180 214, 168 198 C196 184, 226 176, 252 178 C228 158, 222 132, 230 112 C256 128, 286 132, 316 118 C330 96, 366 86, 404 94 C428 100, 444 114, 452 128 C452 112, 446 98, 438 90 C466 88, 492 102, 502 126 C514 116, 526 114, 536 122 C532 138, 524 152, 514 162 C546 154, 574 170, 580 198 C564 196, 548 194, 536 196 C558 214, 566 242, 558 274 C546 294, 534 316, 526 338 C516 294, 490 250, 456 226 C434 212, 412 204, 396 202 C382 224, 358 242, 330 252 C320 238, 326 220, 338 206 C312 228, 290 264, 282 308 C278 322, 276 334, 276 346 Z" />
        </g>

        <g id="${p('sm-eyes')}">
          <g id="${p('sm-eyes-open')}" opacity="1">
            <ellipse id="${p('sm-eye-left')}" cx="366" cy="344" rx="14" ry="25" fill="#1E2022" />
            <ellipse id="${p('sm-eye-right')}" cx="446" cy="344" rx="14" ry="25" fill="#1E2022" />
          </g>
          <g id="${p('sm-eyes-closed')}" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M344 352 C358 366, 376 366, 388 352 M424 352 C438 366, 456 366, 468 352" />
          </g>
        </g>

        <g id="${p('sm-eyebrows')}">
          <g id="${p('sm-brow-neutral')}" opacity="1">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M340 298 C354 284, 374 282, 390 296 M424 294 C442 280, 462 284, 474 298" />
          </g>
          <g id="${p('sm-brow-raised')}" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M342 292 C358 276, 378 276, 390 290 M422 284 C440 268, 462 272, 474 286" />
          </g>
          <g id="${p('sm-brow-thinking')}" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M344 304 C360 298, 378 300, 392 310 M424 286 C442 272, 464 274, 478 288" />
          </g>
          <g id="${p('sm-brow-concerned')}" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M342 292 C358 304, 378 306, 392 300 M422 300 C438 306, 458 302, 474 290" />
          </g>
          <g id="${p('sm-brow-focused')}" opacity="0">
            <path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M344 302 L388 310 M424 310 L470 302" />
          </g>
        </g>

        <g id="${p('sm-mouths')}" data-pivot="${pivotStr('mouth')}">
          <g id="${p('sm-mouth-rest')}" opacity="0"><path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M376 420 L432 420" /></g>
          <g id="${p('sm-mouth-closed')}" opacity="0"><path stroke="#1E2022" stroke-width="12" stroke-linecap="round" d="M371 421 Q405 417 439 421" /></g>
          <g id="${p('sm-mouth-small_open')}" opacity="0"><ellipse cx="405" cy="422" rx="23" ry="15" fill="#1E2022" stroke="#1E2022" stroke-width="12" /></g>
          <g id="${p('sm-mouth-wide_open')}" opacity="0"><path fill="#1E2022" stroke="#1E2022" stroke-width="12" stroke-linejoin="round" d="M362 401 Q405 384 448 401 C444 447, 425 458, 405 458 C385 458, 366 447, 362 401 Z" /><path fill="#FFFFFF" d="M372 404 Q405 394 438 404 L436 414 Q405 420 374 414 Z"/></g>
          <g id="${p('sm-mouth-rounded')}" opacity="0"><ellipse cx="405" cy="422" rx="18" ry="23" fill="#1E2022" stroke="#1E2022" stroke-width="12" /></g>
          <g id="${p('sm-mouth-stretched')}" opacity="0"><path fill="#FFFFFF" stroke="#1E2022" stroke-width="12" stroke-linejoin="round" d="M362 416 Q405 405 448 416 Q405 438 362 416 Z" /></g>
          <g id="${p('sm-mouth-teeth_visible')}" opacity="0">
            <path fill="#FFFFFF" stroke="#1E2022" stroke-width="12" stroke-linejoin="round" d="M364 404 L446 404 C442 440, 424 452, 405 452 C386 452, 368 440, 364 404 Z" />
            <line x1="370" y1="424" x2="440" y2="424" stroke="#1E2022" stroke-width="8" />
          </g>
          <g id="${p('sm-mouth-smile')}" opacity="1"><path fill="#FFFFFF" stroke="#1E2022" stroke-width="12" stroke-linejoin="round" d="M364 402 L446 402 C442 442, 424 456, 405 456 C386 456, 368 442, 364 402 Z" /></g>
        </g>
      </g>
    </g>
  </g>
</svg>`;
}
