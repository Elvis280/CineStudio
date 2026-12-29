# Asset Registries (`docs/asset-registry.md`)

## 1. Doodle Asset Registry (`renderer/assets/doodles/`)
- Registry file: `renderer/assets/doodles/registry.json`
- Runtime resolver: `renderer/src/assets/DoodleRegistry.js`
- Contains **20 semantic SVG illustrations** (`browser`, `server`, `database`, `cloud`, `user`, `document`, `folder`, `code`, `terminal`, `ai_model`, `network`, `api`, `security`, `key`, `container`, `search`, `process`, `pipeline`, `bug`, `success`) plus `generic_fallback.svg`.
- License: **RepoSketch Original (MIT)**, generated locally with zero external dependencies.

## 2. Technology Logo Registry (`renderer/assets/technology/`)
- Registry file: `renderer/assets/technology/registry.json`
- Notice file: `renderer/assets/technology/NOTICE.md`
- Runtime resolver: `renderer/src/assets/TechnologyLogoRegistry.js`
- Exported locally from **`simple-icons` (`CC0-1.0`)** so no brand images are fetched over the network at render time.
- Covers **24 entries** including Python, JavaScript, TypeScript, React, Next.js, Vue, Flask, FastAPI, Django, Node.js, Express, PostgreSQL, MySQL, MongoDB, Redis, Docker, Kubernetes, Git, GitHub, PyTorch, TensorFlow, Jinja2, Click, and Celery.
- Unknown technologies degrade to a deterministic initials badge (`isFallback: true`).
- `partitionByContext()` separates `core_runtime` / `build_or_deployment` technologies from `example_or_demo`, `development`, `testing`, and `documentation` dependencies.

## 3. Character Assets (`renderer/assets/character/`)
- Official video mascot: **VIsEl** (`visel_rig.svg`, `800×1200`, 100% native SVG paths).
- Legacy raster registry preserved under `renderer/assets/character/rig/asset_registry.json` (`61` validated assets).
