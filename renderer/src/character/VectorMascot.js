/**
 * Pure articulated SVG VectorMascotController for RepoSketch's official
 * doodle stick-figure mascot (renderer/assets/character/visel_rig.svg).
 *
 * Every rotation/scale tween attaches an explicit `svgOrigin` matching the
 * SVG's `data-pivot="x y"` attributes so joints stay pinned deterministically
 * when HyperFrames seeks to any frame.
 */

export const VECTOR_PIVOTS = Object.freeze({
  root: "400 1088",
  upperBody: "400 742",
  head: "400 488",
  armLeft: "400 506",
  elbowLeft: "326 616",
  wristLeft: "258 726",
  armRight: "400 506",
  elbowRight: "508 594",
  wristRight: "590 486",
  legLeft: "400 742",
  kneeLeft: "352 902",
  ankleLeft: "304 1054",
  legRight: "400 742",
  kneeRight: "446 902",
  ankleRight: "488 1054",
  mouths: "404 416",
  shadow: "400 1094",
});

export const MOUTH_IDS = Object.freeze([
  "#mouth-smile",
  "#mouth-neutral",
  "#mouth-closed-smile",
  "#mouth-wide-open",
  "#mouth-talking",
]);

export const BROW_IDS = Object.freeze([
  "#brows-neutral",
  "#brows-raised",
  "#brows-thinking",
]);

export class VectorMascotController {
  /**
   * @param {Object} opts
   * @param {Object} opts.timeline - Paused GSAP timeline
   * @param {string} [opts.rootSelector='#visel-rig']
   * @param {string} [opts.idPrefix=''] - Prefix when multiple SVGs are inlined (e.g., 'cu-')
   */
  constructor(opts = {}) {
    if (!opts.timeline) {
      throw new Error("VectorMascotController requires a GSAP timeline");
    }
    this.timeline = opts.timeline;
    this.idPrefix = opts.idPrefix || "";
    this.rootSelector = opts.rootSelector || `#${this.idPrefix}visel-rig`;
  }

  _id(name) {
    const bare = name.startsWith("#") ? name.slice(1) : name;
    return `#${this.idPrefix}${bare}`;
  }

  enter(at = 0.1, { fromX = -220, duration = 0.72 } = {}) {
    this.timeline.fromTo(
      this.rootSelector,
      { x: fromX, opacity: 0 },
      { x: 0, opacity: 1, duration, ease: "back.out(1.4)", immediateRender: false },
      at,
    );
    return this;
  }

  exit(at, { toX = -240, duration = 0.5 } = {}) {
    this.timeline.to(this.rootSelector, { x: toX, opacity: 0, duration, ease: "power2.in" }, at);
    return this;
  }

  startBreathing(at = 0.1, { totalDuration = 22, cycle = 1.15 } = {}) {
    const repeats = Math.max(0, Math.floor(totalDuration / cycle) - 1);
    this.timeline.to(
      this._id("rig-upper-body"),
      {
        scaleY: 1.014,
        y: -4,
        svgOrigin: VECTOR_PIVOTS.upperBody,
        duration: cycle,
        yoyo: true,
        repeat: repeats,
        ease: "sine.inOut",
      },
      at,
    );
    return this;
  }

  blink(at, duration = 0.14) {
    const open = this._id("eyes-open");
    const closed = this._id("eyes-closed");
    this.timeline.set(open, { opacity: 0 }, at);
    this.timeline.set(closed, { opacity: 1 }, at);
    this.timeline.set(open, { opacity: 1 }, at + duration);
    this.timeline.set(closed, { opacity: 0 }, at + duration);
    return this;
  }

  setMouth(mouthId, at) {
    const bare = mouthId.startsWith("#") ? mouthId : `#${mouthId}`;
    const target = MOUTH_IDS.includes(bare) ? bare : MOUTH_IDS[0];
    for (const id of MOUTH_IDS) {
      this.timeline.set(this._id(id), { opacity: id === target ? 1 : 0 }, at);
    }
    return this;
  }

  speakSequence(events = []) {
    for (const [at, mouthId] of events) {
      this.setMouth(mouthId, at);
    }
    return this;
  }

  setBrows(preset = "neutral", at = 0) {
    const key = `#brows-${preset}`;
    const target = BROW_IDS.includes(key) ? key : "#brows-neutral";
    for (const id of BROW_IDS) {
      this.timeline.set(this._id(id), { opacity: id === target ? 1 : 0 }, at);
    }
    return this;
  }

  setActionLines(visible, at) {
    this.timeline.set(this._id("action-lines"), { opacity: visible ? 1 : 0 }, at);
    return this;
  }

  wave(at, { repeat = 3, duration = 0.24 } = {}) {
    this.setActionLines(true, at);
    this.timeline.to(
      this._id("arm-right"),
      { rotation: -12, svgOrigin: VECTOR_PIVOTS.armRight, duration, yoyo: true, repeat, ease: "sine.inOut" },
      at,
    );
    this.timeline.to(
      this._id("arm-right-elbow"),
      { rotation: 18, svgOrigin: VECTOR_PIVOTS.elbowRight, duration, yoyo: true, repeat, ease: "sine.inOut" },
      at,
    );
    return this;
  }

  point(at, { hop = true } = {}) {
    this.setActionLines(true, at);
    this.setBrows("raised", at);
    this.setMouth("#mouth-wide-open", at + 0.1);
    this.timeline.to(
      this._id("rig-upper-body"),
      { rotation: 4, svgOrigin: VECTOR_PIVOTS.upperBody, duration: 0.35, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("arm-right"),
      { rotation: -10, svgOrigin: VECTOR_PIVOTS.armRight, duration: 0.35, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("arm-right-elbow"),
      { rotation: 28, svgOrigin: VECTOR_PIVOTS.elbowRight, duration: 0.35, ease: "power2.out" },
      at,
    );
    if (hop) {
      this.celebrate(at + 1.0);
    }
    return this;
  }

  think(at) {
    this.setActionLines(false, at);
    this.setBrows("thinking", at + 0.1);
    this.setMouth("#mouth-neutral", at + 0.1);
    this.timeline.to(
      this._id("rig-upper-body"),
      { rotation: 0, svgOrigin: VECTOR_PIVOTS.upperBody, duration: 0.35, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("arm-right"),
      { rotation: 24, svgOrigin: VECTOR_PIVOTS.armRight, duration: 0.4, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("arm-right-elbow"),
      { rotation: -12, svgOrigin: VECTOR_PIVOTS.elbowRight, duration: 0.4, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("rig-head"),
      { rotation: -9, svgOrigin: VECTOR_PIVOTS.head, duration: 0.55, yoyo: true, repeat: 1, ease: "sine.inOut" },
      at + 0.1,
    );
    return this;
  }

  celebrate(at, { height = 22 } = {}) {
    this.timeline.to(
      this.rootSelector,
      { y: -height, duration: 0.24, yoyo: true, repeat: 1, ease: "power2.out" },
      at,
    );
    this.timeline.to(
      this._id("layer-ground-shadow"),
      { scaleX: 0.84, svgOrigin: VECTOR_PIVOTS.shadow, duration: 0.24, yoyo: true, repeat: 1, ease: "power2.out" },
      at,
    );
    return this;
  }

  farewell(at) {
    this.setBrows("raised", at);
    this.setMouth("#mouth-wide-open", at);
    this.timeline.to(
      this._id("rig-head"),
      { rotation: 6, svgOrigin: VECTOR_PIVOTS.head, duration: 0.3, ease: "power2.out" },
      at,
    );
    this.wave(at, { repeat: 4, duration: 0.22 });
    return this;
  }

  resetPose(at, { duration = 0.35 } = {}) {
    this.timeline.to(this._id("rig-upper-body"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.upperBody, duration }, at);
    this.timeline.to(this._id("rig-head"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.head, duration }, at);
    this.timeline.to(this._id("arm-right"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.armRight, duration }, at);
    this.timeline.to(this._id("arm-right-elbow"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.elbowRight, duration }, at);
    this.timeline.to(this._id("arm-left"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.armLeft, duration }, at);
    this.timeline.to(this._id("arm-left-elbow"), { rotation: 0, svgOrigin: VECTOR_PIVOTS.elbowLeft, duration }, at);
    this.setBrows("neutral", at);
    this.setMouth("#mouth-smile", at);
    return this;
  }
}
