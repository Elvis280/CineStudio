/**
 * MouthController driven by deterministic timestamped speech events.
 * Uses full-head mouth visemes (`mouths/*.webp`) in talking-head mode.
 * Does NOT claim phoneme-accurate lip-sync; standalone overlays are disabled pending a blank base face.
 */

import { MOUTH_STATE_ASSETS } from "./characterConfig.js";

export class MouthController {
  constructor(registry) {
    this._registry = registry;
    this.currentState = "rest";
  }

  resolveMouthAsset(state = "rest") {
    const key = String(state || "rest").toLowerCase();
    const mapped = MOUTH_STATE_ASSETS[key] || MOUTH_STATE_ASSETS.rest;
    const valid = this._registry.has(mapped);
    const assetId = valid ? mapped : MOUTH_STATE_ASSETS.rest;
    return {
      state: key in MOUTH_STATE_ASSETS ? key : "rest",
      assetId,
      usedFallback: !valid || !(key in MOUTH_STATE_ASSETS),
      entry: this._registry.get(assetId),
      mode: "talking_head_full_crop",
    };
  }

  /**
   * Convert a list of timestamped speech events `{ time, state, duration? }`
   * into deterministic GSAP visibility toggles on full-head mouth layers.
   */
  scheduleSpeechEvents(timeline, events, { layerSelectorFn, startTime = 0, endState = "rest" } = {}) {
    if (!Array.isArray(events) || events.length === 0) return [];
    const sorted = [...events].sort((a, b) => a.time - b.time);
    const applied = [];

    for (const evt of sorted) {
      const resolved = this.resolveMouthAsset(evt.state);
      const t = startTime + evt.time;
      if (timeline && typeof layerSelectorFn === "function") {
        const allIds = Object.values(MOUTH_STATE_ASSETS);
        const uniqueIds = [...new Set(allIds)];
        for (const aid of uniqueIds) {
          const sel = layerSelectorFn(aid);
          if (sel) timeline.set(sel, { opacity: aid === resolved.assetId ? 1 : 0 }, t);
        }
      }
      applied.push({ time: t, ...resolved });
    }

    // Return to rest at end of last event
    const last = sorted[sorted.length - 1];
    const endT = startTime + last.time + (last.duration ?? 0.2);
    const rest = this.resolveMouthAsset(endState);
    if (timeline && typeof layerSelectorFn === "function") {
      const uniqueIds = [...new Set(Object.values(MOUTH_STATE_ASSETS))];
      for (const aid of uniqueIds) {
        const sel = layerSelectorFn(aid);
        if (sel) timeline.set(sel, { opacity: aid === rest.assetId ? 1 : 0 }, endT);
      }
    }
    applied.push({ time: endT, ...rest });
    return applied;
  }
}
