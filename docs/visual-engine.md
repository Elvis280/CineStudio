# RepoSketch Educational Visual Engine (`docs/visual-engine.md`)

## Overview
Milestone 6 introduces a data-driven visual engine under `renderer/src/` that converts validated `VideoStoryboard` and compiled `VideoTimeline` records into deterministic, HyperFrames-compatible `1920×1080` compositions with zero runtime CDN requests.

## Shared Design System
Source of truth:
- `renderer/src/design/designSystem.js` (`DESIGN_TOKENS`)
- `renderer/src/design/designTokens.css`

Key tokens:
- **Canvas:** `1920×1080` (`16:9`)
- **Paper background:** `#faf7ed` (solid `background-color` on `#stage`, dot-grid on separate `.rs-bg-dot-grid` child layer to satisfy HyperFrames `reference_background` lint checks)
- **Primary accent:** dark teal `#1a535c` (soft fill `#e3f1f2`)
- **Emphasis accent:** amber `#f59e0b` (soft fill `#fef3c7`)
- **Ink:** `#1e2022` (muted `#5b616a`)
- **Safe zones:**
  - Mascot zone: `{ x: 40, y: 240, width: 470, height: 780 }`
  - Caption zone: `{ x: 520, y: 928, width: 1320, height: 108 }`
  - Content with mascot: `{ x: 540, y: 190, width: 1316, height: 710 }`
  - Full-width content (dense diagrams/code): `{ x: 64, y: 176, width: 1792, height: 732 }`

## Original-Text Subtitles
`backend/audio/subtitles.py` maps spoken TTS word timings back to the original narration text via `project_timings_to_original_text()` so captions display `HTTP`, `APIs`, `WSGI`, `SQL`, `URL`, `JSON`, and `PyTorch` instead of phonetic TTS spellings like `H T T P` or `whiskey`.

## Deterministic Procedural Drawing
`renderer/src/animations/sketchDraw.js` provides seeded, deterministic SVG path generators (`sketchRectPath`, `sketchEllipsePath`, `sketchUnderlinePath`, `sketchArrow`) with zero uncontrolled randomness.
