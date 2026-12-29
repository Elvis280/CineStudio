/**
 * Maps storyboard actions to teaching pose assets with deterministic idle fallback.
 */

import { ACTION_TO_POSE_ASSET, IDLE_POSE_ASSET_ID } from "./characterConfig.js";

export class PoseController {
  constructor(registry) {
    this._registry = registry;
    this.currentPoseId = IDLE_POSE_ASSET_ID;
  }

  resolvePoseAsset(actionOrPoseId) {
    if (!actionOrPoseId) {
      return {
        assetId: IDLE_POSE_ASSET_ID,
        usedFallback: true,
        entry: this._registry.get(IDLE_POSE_ASSET_ID),
      };
    }

    // Direct asset ID lookup
    if (this._registry.has(actionOrPoseId)) {
      return {
        assetId: actionOrPoseId,
        usedFallback: false,
        entry: this._registry.get(actionOrPoseId),
      };
    }

    const mapped = ACTION_TO_POSE_ASSET[actionOrPoseId];
    if (mapped && this._registry.has(mapped)) {
      return {
        assetId: mapped,
        usedFallback: false,
        entry: this._registry.get(mapped),
      };
    }

    // Graceful fallback to neutral front turnaround
    return {
      assetId: IDLE_POSE_ASSET_ID,
      usedFallback: true,
      entry: this._registry.get(IDLE_POSE_ASSET_ID),
    };
  }

  /**
   * Compute baseline-anchored vertical offset so switching poses never jumps vertically.
   */
  computeBaselineOffset(assetEntry, targetHeightPx) {
    if (!assetEntry || !assetEntry.height) return 0;
    const baselineNorm = typeof assetEntry.baselineNorm === "number" ? assetEntry.baselineNorm : 0.95;
    const remainingFromBottom = (1.0 - baselineNorm) * targetHeightPx;
    return Math.round(remainingFromBottom);
  }
}
