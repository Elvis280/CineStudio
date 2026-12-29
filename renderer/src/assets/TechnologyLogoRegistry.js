/**
 * Local Technology Logo Registry (Milestone 6).
 * Resolves repository-evidenced technology names to locally stored Simple Icons SVGs.
 * Never downloads remote logo assets at render time.
 */

function normalizeTechKey(name) {
  return String(name || '')
    .toLowerCase()
    .trim()
    .replace(/\.js\b/g, 'js')
    .replace(/[^a-z0-9]+/g, '');
}

const ALIAS_MAP = {
  python3: 'python',
  py: 'python',
  js: 'javascript',
  ts: 'typescript',
  reactjs: 'react',
  nextjs: 'nextjs',
  vuejs: 'vue',
  vue3: 'vue',
  nodejs: 'nodejs',
  expressjs: 'express',
  postgres: 'postgresql',
  psql: 'postgresql',
  mongo: 'mongodb',
  k8s: 'kubernetes',
  torch: 'pytorch',
  tf: 'tensorflow',
};

export class TechnologyLogoRegistry {
  /**
   * @param {object} manifest - Parsed renderer/assets/technology/registry.json
   */
  constructor(manifest) {
    this.version = manifest?.version || '1.0.0';
    this.license = manifest?.license || 'CC0-1.0 (Simple Icons)';
    this.logos = Array.isArray(manifest?.logos) ? manifest.logos : [];
    this.byKey = new Map();

    for (const logo of this.logos) {
      if (!logo?.id) continue;
      this.byKey.set(normalizeTechKey(logo.id), logo);
      if (logo.name) this.byKey.set(normalizeTechKey(logo.name), logo);
      for (const alias of logo.aliases || []) {
        this.byKey.set(normalizeTechKey(alias), logo);
      }
    }
  }

  /**
   * Resolve a technology name to a local logo entry or an explicit generic fallback.
   */
  resolve(name) {
    const raw = String(name || '').trim();
    const norm = normalizeTechKey(raw);
    const key = ALIAS_MAP[norm] || norm;
    if (key && this.byKey.has(key)) {
      return { ...this.byKey.get(key), isFallback: false };
    }
    const initials = (raw || '?')
      .replace(/[^A-Za-z0-9 ]+/g, ' ')
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0].toUpperCase())
      .join('') || '?';
    return {
      id: `generic_${key || 'unknown'}`,
      name: raw || 'Technology',
      path: null,
      hex: '#1a535c',
      initials,
      license: 'RepoSketch Generic Badge',
      isFallback: true,
    };
  }

  /**
   * Filter technologies so core runtime technologies are prioritized and
   * example/development/testing deps are explicitly separated.
   */
  partitionByContext(technologies = []) {
    const core = [];
    const supporting = [];
    for (const t of technologies) {
      const ctx = String(t?.context || 'core_runtime').toLowerCase();
      if (ctx === 'core_runtime' || ctx === 'build_or_deployment') {
        core.push(t);
      } else {
        supporting.push(t);
      }
    }
    return { core, supporting };
  }
}
