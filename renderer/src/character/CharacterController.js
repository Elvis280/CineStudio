/**
 * Unified CharacterController contributing deterministic, seekable tweens to a GSAP timeline.
 * No wall-clock timers, no randomness, no independent skeletal limb animation.
 */

import { CHARACTER_POSITIONS } from "./characterConfig.js";
import { ExpressionController } from "./ExpressionController.js";
import { MouthController } from "./MouthController.js";
import { PoseController } from "./PoseController.js";

export class CharacterController {
  /**
   * @param {Object} opts
   * @param {import('./CharacterAssetRegistry.js').CharacterAssetRegistry} opts.registry
   * @param {Object} opts.timeline - Paused GSAP timeline
   * @param {string} opts.rootSelector - Outer mascot container selector (e.g., '#mascot')
   * @param {Function} opts.poseLayerSelector - Maps assetId -> DOM selector for pose/turnaround layer
   * @param {Function} opts.expressionLayerSelector - Maps assetId -> DOM selector for expression layer
   * @param {Function} opts.mouthLayerSelector - Maps assetId -> DOM selector for talking-head mouth layer
   * @param {string[]} opts.allPoseIds - All registered pose layer asset IDs mounted in DOM
   * @param {string[]} opts.allExpressionIds - All registered expression layer asset IDs mounted in DOM
   * @param {string[]} opts.allMouthIds - All registered mouth layer asset IDs mounted in DOM
   */
  constructor(opts) {
    this.registry = opts.registry;
    this.timeline = opts.timeline;
    this.rootSelector = opts.rootSelector || "#mascot";
    this.poseLayerSelector = opts.poseLayerSelector;
    this.expressionLayerSelector = opts.expressionLayerSelector;
    this.mouthLayerSelector = opts.mouthLayerSelector;
    this.allPoseIds = opts.allPoseIds || [];
    this.allExpressionIds = opts.allExpressionIds || [];
    this.allMouthIds = opts.allMouthIds || [];

    this.pose = new PoseController(this.registry);
    this.expression = new ExpressionController(this.registry);
    this.mouth = new MouthController(this.registry);

    this.currentMode = "full_body"; // full_body | closeup | talking_head
    this.currentFacing = 1; // 1 = right/front, -1 = mirrored left
  }

  _resolvePosition(position) {
    if (typeof position === "string") {
      return CHARACTER_POSITIONS[position] || CHARACTER_POSITIONS.left;
    }
    return {
      x: position?.x ?? CHARACTER_POSITIONS.left.x,
      y: position?.y ?? 0,
      baselineY: position?.baselineY ?? 1010,
    };
  }

  _toggleGroup(ids, selectorFn, activeId, atTime) {
    if (!selectorFn || !this.timeline) return;
    for (const id of ids) {
      const sel = selectorFn(id);
      if (sel) this.timeline.set(sel, { opacity: id === activeId ? 1 : 0 }, atTime);
    }
  }

  setPosition(position, atTime = 0) {
    const pos = this._resolvePosition(position);
    this.timeline.set(this.rootSelector, { x: pos.x, y: pos.y }, atTime);
    return this;
  }

  moveTo(position, { at = 0, duration = 0.7, ease = "power2.inOut" } = {}) {
    const pos = this._resolvePosition(position);
    this.timeline.to(this.rootSelector, { x: pos.x, y: pos.y, duration, ease }, at);
    return this;
  }

  setScale(scale, { at = 0, duration = 0.4, ease = "power2.out" } = {}) {
    if (duration <= 0) {
      this.timeline.set(this.rootSelector, { scaleX: scale * this.currentFacing, scaleY: scale }, at);
    } else {
      this.timeline.to(
        this.rootSelector,
        { scaleX: scale * this.currentFacing, scaleY: scale, duration, ease },
        at
      );
    }
    return this;
  }

  faceDirection(direction, atTime = 0) {
    this.currentFacing = direction === "left" ? -1 : 1;
    this.timeline.set(this.rootSelector, { scaleX: this.currentFacing }, atTime);
    return this;
  }

  show(atTime = 0) {
    this.timeline.set(this.rootSelector, { opacity: 1 }, atTime);
    return this;
  }

  hide(atTime = 0) {
    this.timeline.set(this.rootSelector, { opacity: 0 }, atTime);
    return this;
  }

  enter({ from = "offscreen_left", to = "left", at = 0, duration = 0.75, pose = "introduce" } = {}) {
    const start = this._resolvePosition(from);
    const end = this._resolvePosition(to);
    this.setPose(pose, { at });
    this.timeline.fromTo(
      this.rootSelector,
      { x: start.x, y: start.y, opacity: 0 },
      { x: end.x, y: end.y, opacity: 1, duration, ease: "power3.out", immediateRender: false },
      at
    );
    return this;
  }

  exit({ to = "offscreen_left", at = 0, duration = 0.65 } = {}) {
    const end = this._resolvePosition(to);
    this.timeline.to(
      this.rootSelector,
      { x: end.x, y: end.y, opacity: 0, duration, ease: "power2.in" },
      at
    );
    return this;
  }

  setPose(actionOrAssetId, { at = 0, squash = true } = {}) {
    const resolved = this.pose.resolvePoseAsset(actionOrAssetId);
    this.currentMode = "full_body";
    this._toggleGroup(this.allExpressionIds, this.expressionLayerSelector, null, at);
    this._toggleGroup(this.allMouthIds, this.mouthLayerSelector, null, at);
    this._toggleGroup(this.allPoseIds, this.poseLayerSelector, resolved.assetId, at);
    if (squash) {
      this.timeline.fromTo(
        this.rootSelector,
        { scaleX: 1.035 * this.currentFacing, scaleY: 0.965 },
        { scaleX: this.currentFacing, scaleY: 1, duration: 0.24, ease: "back.out(1.8)", immediateRender: false },
        at
      );
    }
    return resolved;
  }

  setExpression(name, { at = 0, mode = "closeup" } = {}) {
    const resolved = this.expression.resolveExpression(name, { mode });
    if (!resolved.compatible) {
      return this.setPose(name, { at });
    }
    this.currentMode = mode;
    this._toggleGroup(this.allPoseIds, this.poseLayerSelector, null, at);
    this._toggleGroup(this.allMouthIds, this.mouthLayerSelector, null, at);
    this._toggleGroup(this.allExpressionIds, this.expressionLayerSelector, resolved.assetId, at);
    return resolved;
  }

  speak(events, { at = 0, endState = "rest" } = {}) {
    this.currentMode = "talking_head";
    this._toggleGroup(this.allPoseIds, this.poseLayerSelector, null, at);
    this._toggleGroup(this.allExpressionIds, this.expressionLayerSelector, null, at);
    return this.mouth.scheduleSpeechEvents(this.timeline, events, {
      layerSelectorFn: this.mouthLayerSelector,
      startTime: at,
      endState,
    });
  }

  stopSpeaking({ at = 0, returnPose = "explain" } = {}) {
    return this.setPose(returnPose, { at, squash: false });
  }

  emphasize({ at = 0, duration = 0.45 } = {}) {
    this.timeline.to(
      this.rootSelector,
      { y: -18, duration: duration * 0.45, ease: "power2.out", yoyo: true, repeat: 1 },
      at
    );
    return this;
  }

  present({ at = 0 } = {}) {
    return this.setPose("present", { at });
  }

  think({ at = 0 } = {}) {
    return this.setPose("think", { at });
  }

  pointAt({ at = 0 } = {}) {
    return this.setPose("point", { at });
  }
}
