/**
 * Semantic Doodle Asset Registry (Milestone 6).
 * Resolves concept keywords/tags to local hand-drawn SVG assets with safe fallback.
 */

export class DoodleRegistry {
  /**
   * @param {object} manifest - Parsed renderer/assets/doodles/registry.json
   */
  constructor(manifest) {
    this.version = manifest?.version || '1.0.0';
    this.assets = Array.isArray(manifest?.assets) ? manifest.assets : [];
    this.byId = new Map();
    this.tagIndex = new Map();

    for (const asset of this.assets) {
      if (!asset?.id || !asset?.path) continue;
      this.byId.set(String(asset.id).toLowerCase(), asset);
      for (const tag of asset.tags || []) {
        const key = String(tag).toLowerCase().trim();
        if (key && !this.tagIndex.has(key)) {
          this.tagIndex.set(key, asset);
        }
      }
    }
    this.fallbackAsset = this.byId.get('generic_fallback') || {
      id: 'generic_fallback',
      path: 'assets/doodles/generic_fallback.svg',
      label: 'Component',
      tags: ['fallback', 'generic', 'unknown'],
      viewBox: '0 0 120 120',
      width: 120,
      height: 120,
      license: 'RepoSketch Original (MIT)',
      source: 'local',
      supported_animations: ['reveal', 'highlight', 'zoom', 'dim'],
    };
  }

  /**
   * Resolve a doodle asset by exact ID, tag, or fuzzy substring.
   * Always returns a valid asset record (never throws) with `isFallback` flag.
   */
  resolve(query, fallbackLabel = null) {
    const q = String(query || '').toLowerCase().trim().replace(/[\s-]+/g, '_');
    if (!q) {
      return { ...this.fallbackAsset, label: fallbackLabel || 'Component', isFallback: true };
    }
    if (this.byId.has(q)) {
      return { ...this.byId.get(q), isFallback: false };
    }
    const qSpace = q.replace(/_/g, ' ');
    if (this.tagIndex.has(qSpace)) {
      return { ...this.tagIndex.get(qSpace), isFallback: false };
    }
    if (this.tagIndex.has(q)) {
      return { ...this.tagIndex.get(q), isFallback: false };
    }
    for (const [tag, asset] of this.tagIndex.entries()) {
      if (qSpace.includes(tag) || tag.includes(qSpace)) {
        return { ...asset, isFallback: false };
      }
    }
    return {
      ...this.fallbackAsset,
      label: fallbackLabel || String(query || 'Component'),
      isFallback: true,
    };
  }

  listIds() {
    return Array.from(this.byId.keys());
  }
}
