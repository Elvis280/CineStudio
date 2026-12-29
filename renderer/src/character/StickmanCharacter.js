/**
 * Procedural StickmanCharacter Controller (Milestone 6.1).
 * Compatible with CharacterController's core timeline API plus analytical IK
 * target pointing, 10 procedural expressions, 8 mouth shapes, and prop anchors.
 */

import { pivotStr } from './StickmanRig.js';
import { solveArmIK } from './StickmanIK.js';
import { BROW_GROUPS, resolveExpression } from './StickmanExpressions.js';
import { StickmanMouthController } from './StickmanMouthController.js';
import { POSE_PRESETS, registerStickmanPose } from './StickmanAnimations.js';

export const STICKMAN_PROPS = Object.freeze({
  laptop: 'assets/doodles/code.svg',
  document: 'assets/doodles/document.svg',
  pencil: 'assets/doodles/process.svg',
  magnifying_glass: 'assets/doodles/search.svg',
  light_bulb: 'assets/doodles/ai_model.svg',
  warning: 'assets/doodles/bug.svg',
});

export class StickmanCharacter {
  /**
   * @param {Object} opts
   * @param {Object} opts.timeline - Paused GSAP timeline
   * @param {string} [opts.rootSelector='#stickman-svg']
   * @param {string} [opts.idPrefix='']
   * @param {Object} [opts.placement] - Screen placement { left, top, width, height }
   */
  constructor(opts = {}) {
    if (!opts.timeline) {
      throw new Error('StickmanCharacter requires a GSAP timeline');
    }
    this.timeline = opts.timeline;
    this.idPrefix = opts.idPrefix || '';
    this.rootSelector = opts.rootSelector || `#${this.idPrefix}stickman-svg`;
    this.placement = opts.placement || { left: 34, top: 340, width: 470, height: 705 };
    this.mouth = new StickmanMouthController(this.timeline, { idPrefix: this.idPrefix });
    this.style = 'stickman';
  }

  _sel = (id) => {
    const bare = id.startsWith('#') ? id.slice(1) : id;
    return `#${this.idPrefix}${bare}`;
  };

  setMotionMarks(visible, at = 0) {
    this.timeline.set(this._sel('sm-motion-marks'), { opacity: visible ? 1 : 0 }, at);
    return this;
  }

  setExpression(name = 'neutral', at = 0, duration = 0.25) {
    const exp = resolveExpression(name);
    const activeBrow = `sm-brow-${exp.brow}`;
    for (const b of BROW_GROUPS) {
      this.timeline.set(this._sel(b), { opacity: b === activeBrow ? 1 : 0 }, at);
    }
    this.mouth.setMouth(exp.mouth, at);
    this.timeline.to(this._sel('sm-head'), { rotation: exp.headTilt, svgOrigin: pivotStr('neck'), duration, ease: 'power2.out' }, at);
    this.timeline.to(this._sel('sm-eye-left'), { attr: { cx: 366 + exp.gazeX, cy: 344 + exp.gazeY }, duration }, at);
    this.timeline.to(this._sel('sm-eye-right'), { attr: { cx: 446 + exp.gazeX, cy: 344 + exp.gazeY }, duration }, at);
    return this;
  }

  blink(at, duration = 0.13) {
    this.timeline.set(this._sel('sm-eyes-open'), { opacity: 0 }, at);
    this.timeline.set(this._sel('sm-eyes-closed'), { opacity: 1 }, at);
    this.timeline.set(this._sel('sm-eyes-open'), { opacity: 1 }, at + duration);
    this.timeline.set(this._sel('sm-eyes-closed'), { opacity: 0 }, at + duration);
    return this;
  }

  speakEvents(events = [], opts = {}) {
    return this.mouth.applyEvents(events, opts);
  }

  idle(at = 0, { totalDuration = 20, cycle = 1.2 } = {}) {
    const repeats = Math.max(0, Math.floor(totalDuration / cycle) - 1);
    this.timeline.to(
      this._sel('sm-upper-body'),
      { scaleY: 1.013, y: -3, svgOrigin: pivotStr('hip'), duration: cycle, yoyo: true, repeat: repeats, ease: 'sine.inOut' },
      at,
    );
    return this;
  }

  enter({ at = 0, fromX = -220, duration = 0.65 } = {}) {
    this.timeline.fromTo(
      this.rootSelector,
      { x: fromX, opacity: 0 },
      { x: 0, opacity: 1, duration, ease: 'back.out(1.4)', immediateRender: false },
      at,
    );
    return this;
  }

  exit({ at = 0, toX = -260, duration = 0.45 } = {}) {
    this.timeline.to(this.rootSelector, { x: toX, opacity: 0, duration, ease: 'power2.in' }, at);
    return this;
  }

  walk({ at = 0, toX = 160, duration = 1.4, steps = 4 } = {}) {
    const stepDur = duration / Math.max(2, steps);
    this.timeline.to(this.rootSelector, { x: toX, duration, ease: 'power1.inOut' }, at);
    for (let i = 0; i < steps; i++) {
      const s = at + i * stepDur;
      const dir = i % 2 === 0 ? 1 : -1;
      registerStickmanPose(
        this.timeline,
        this._sel,
        { legL: dir * 18, kneeL: dir > 0 ? 8 : 2, legR: -dir * 18, kneeR: dir < 0 ? 8 : 2, armL: -dir * 14, armR: dir * 12 },
        s,
        stepDur * 0.5,
        'sine.inOut',
      );
    }
    registerStickmanPose(this.timeline, this._sel, POSE_PRESETS.neutral, at + duration, 0.25);
    return this;
  }

  wave(at = 0, { repeat = 3, duration = 0.22 } = {}) {
    this.setMotionMarks(true, at);
    this.timeline.to(this._sel('sm-arm-right-upper'), { rotation: -12, svgOrigin: pivotStr('shoulderRight'), duration, yoyo: true, repeat, ease: 'sine.inOut' }, at);
    this.timeline.to(this._sel('sm-arm-right-forearm'), { rotation: 18, svgOrigin: pivotStr('elbowRight'), duration, yoyo: true, repeat, ease: 'sine.inOut' }, at);
    return this;
  }

  applyPose(name = 'neutral', at = 0, duration = 0.35) {
    const preset = POSE_PRESETS[name] || POSE_PRESETS.neutral;
    registerStickmanPose(this.timeline, this._sel, preset, at, duration);
    return this;
  }

  present(at = 0) { this.setMotionMarks(false, at); this.setExpression('happy', at); return this.applyPose('present', at); }
  explain(at = 0) { this.setMotionMarks(false, at); this.setExpression('focused', at); return this.applyPose('explain', at); }
  compare(at = 0) { this.setMotionMarks(false, at); this.setExpression('thinking', at); return this.applyPose('compare', at); }
  think(at = 0) { this.setMotionMarks(false, at); this.setExpression('thinking', at); return this.applyPose('think', at); }
  shrug(at = 0) { this.setMotionMarks(false, at); this.setExpression('confused', at); return this.applyPose('shrug', at); }
  emphasize(at = 0) { this.setMotionMarks(true, at); this.setExpression('confident', at); return this.applyPose('emphasize', at); }
  warn(at = 0) { this.setMotionMarks(true, at); this.setExpression('concerned', at); return this.applyPose('warn', at); }
  realize(at = 0) { this.setMotionMarks(true, at); this.setExpression('surprised', at); return this.applyPose('realize', at); }
  sit(at = 0) { this.setMotionMarks(false, at); this.setExpression('neutral', at); return this.applyPose('sit', at, 0.45); }
  write(at = 0) { this.setMotionMarks(false, at); this.setExpression('focused', at); return this.applyPose('write', at); }
  pointLeft(at = 0) { this.setMotionMarks(true, at); return this.applyPose('pointLeft', at); }
  pointRight(at = 0) { this.setMotionMarks(true, at); return this.applyPose('pointRight', at); }

  celebrate(at = 0, height = 22) {
    this.setExpression('excited', at);
    this.setMotionMarks(true, at);
    this.timeline.to(this._sel('sm-root'), { y: -height, duration: 0.24, yoyo: true, repeat: 1, ease: 'power2.out' }, at);
    this.timeline.to(this._sel('sm-shadow'), { scaleX: 0.84, svgOrigin: pivotStr('groundShadow'), duration: 0.24, yoyo: true, repeat: 1, ease: 'power2.out' }, at);
    return this;
  }

  signOff(at = 0) {
    this.setExpression('happy', at);
    return this.wave(at, { repeat: 4, duration: 0.22 });
  }

  /**
   * Analytical IK target-based pointing.
   * Accepts screen coordinates (1920x1080) or local SVG coordinates ({ local: true }).
   */
  pointAt(targetX, targetY, { at = 0, duration = 0.4, arm = null, local = false } = {}) {
    let lx = targetX;
    let ly = targetY;
    if (!local) {
      const sx = 800 / (this.placement.width || 470);
      const sy = 1200 / (this.placement.height || 705);
      lx = (targetX - (this.placement.left || 0)) * sx;
      ly = (targetY - (this.placement.top || 0)) * sy;
    }
    const chosenArm = arm || (lx < 400 ? 'left' : 'right');
    const ik = solveArmIK(lx, ly, chosenArm);
    const upperId = chosenArm === 'left' ? 'sm-arm-left-upper' : 'sm-arm-right-upper';
    const foreId = chosenArm === 'left' ? 'sm-arm-left-forearm' : 'sm-arm-right-forearm';
    const upperPivot = chosenArm === 'left' ? 'shoulderLeft' : 'shoulderRight';
    const elbowPivot = chosenArm === 'left' ? 'elbowLeft' : 'elbowRight';

    this.setMotionMarks(true, at);
    this.timeline.to(this._sel(upperId), { rotation: ik.shoulderRotation, svgOrigin: pivotStr(upperPivot), duration, ease: 'power2.out' }, at);
    this.timeline.to(this._sel(foreId), { rotation: ik.elbowRotation, svgOrigin: pivotStr(elbowPivot), duration, ease: 'power2.out' }, at);
    return ik;
  }

  showProp(hand = 'right', at = 0) {
    this.timeline.set(this._sel(hand === 'left' ? 'sm-prop-left' : 'sm-prop-right'), { opacity: 1 }, at);
    return this;
  }

  hideProp(hand = 'right', at = 0) {
    this.timeline.set(this._sel(hand === 'left' ? 'sm-prop-left' : 'sm-prop-right'), { opacity: 0 }, at);
    return this;
  }
}
