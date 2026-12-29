/**
 * Normalized CharacterAssetRegistry backed by renderer/assets/character/rig/asset_registry.json.
 * Validates active references and degrades gracefully when optional assets are missing.
 */

export class CharacterAssetRegistry {
  constructor(registryData = { assets: {} }) {
    this.version = registryData.version || "1.0.0";
    this.characterId = registryData.characterId || "reposketch_mascot";
    this._assets = new Map();
    const rawAssets = registryData.assets || {};
    for (const [id, entry] of Object.entries(rawAssets)) {
      this._assets.set(id, Object.freeze({ ...entry }));
    }
  }

  get size() {
    return this._assets.size;
  }

  has(assetId) {
    return this._assets.has(assetId);
  }

  get(assetId) {
    return this._assets.get(assetId) || null;
  }

  getPath(assetId, fallbackId = null) {
    const entry = this.get(assetId);
    if (entry && entry.path) return entry.path;
    if (fallbackId) {
      const fb = this.get(fallbackId);
      if (fb && fb.path) return fb.path;
    }
    return null;
  }

  listByCategory(category) {
    const out = [];
    for (const entry of this._assets.values()) {
      if (entry.category === category) out.push(entry);
    }
    return out;
  }

  /**
   * Validate required fields and optional path-existence predicate.
   * Returns { valid, errors, warnings }.
   */
  validate({ existsFn = null } = {}) {
    const errors = [];
    const warnings = [];
    for (const [id, entry] of this._assets.entries()) {
      if (!entry.path || typeof entry.path !== "string") {
        errors.push(`Asset '${id}' is missing a valid path.`);
        continue;
      }
      if (!entry.width || !entry.height) {
        errors.push(`Asset '${id}' is missing dimensions.`);
      }
      if (!entry.category) {
        errors.push(`Asset '${id}' is missing category.`);
      }
      if (entry.path.includes("rig/parts/")) {
        errors.push(`Asset '${id}' references deleted rig/parts/ directory.`);
      }
      if (existsFn && !existsFn(entry.path)) {
        warnings.push(`Asset '${id}' file not found: ${entry.path}`);
      }
    }
    return {
      valid: errors.length === 0,
      errors,
      warnings,
    };
  }
}
