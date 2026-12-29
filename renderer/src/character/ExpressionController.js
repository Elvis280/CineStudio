/**
 * ExpressionController enforcing compatibility between full head-and-shoulder expressions
 * and presentation modes (closeup / reaction only — never overlaid onto full-body poses).
 */

import { EXPRESSION_ASSETS, EXPRESSION_COMPATIBILITY } from "./characterConfig.js";

export class ExpressionController {
  constructor(registry) {
    this._registry = registry;
    this.currentExpression = "neutral";
  }

  isCompatibleWithMode(mode) {
    const rule = EXPRESSION_COMPATIBILITY[mode];
    return Boolean(rule && rule.allowed);
  }

  resolveExpression(name, { mode = "closeup" } = {}) {
    if (!this.isCompatibleWithMode(mode)) {
      const rule = EXPRESSION_COMPATIBILITY[mode] || { fallbackMode: "pose_swap" };
      return {
        compatible: false,
        assetId: null,
        fallbackMode: rule.fallbackMode,
        entry: null,
      };
    }

    const mapped = EXPRESSION_ASSETS[name] || EXPRESSION_ASSETS.neutral;
    const usedFallback = !(name in EXPRESSION_ASSETS) || !this._registry.has(mapped);
    const assetId = this._registry.has(mapped) ? mapped : EXPRESSION_ASSETS.neutral;

    return {
      compatible: true,
      assetId,
      usedFallback,
      entry: this._registry.get(assetId),
    };
  }
}
