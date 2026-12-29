# RepoSketch Character Animation & HyperFrames Engine (Milestone 4)

The character engine drives the approved RepoSketch mascot using **deterministic, seekable GSAP timelines** inside **HyperFrames** (`1920×1080`). No skeletal limb rigging, no wall-clock timers, and no deleted `rig/parts/` assets are required.

## Asset Registry

- Canonical registry: [renderer/assets/character/rig/asset_registry.json](file:///c:/Users/devan/Desktop/qqqqq/RepoSketch/renderer/assets/character/rig/asset_registry.json) (`61` validated assets).
- Loader/validator: [renderer/src/character/CharacterAssetRegistry.js](file:///c:/Users/devan/Desktop/qqqqq/RepoSketch/renderer/src/character/CharacterAssetRegistry.js).
- Obsolete `rig/parts/` references were stripped from `manifest.json` and `parts_rig.json`.
- Missing optional assets degrade gracefully via fallback IDs (e.g., `turnaround.front`).

## CharacterController API

Located at [renderer/src/character/CharacterController.js](file:///c:/Users/devan/Desktop/qqqqq/RepoSketch/renderer/src/character/CharacterController.js):

- **Staging:** `enter`, `exit`, `show`, `hide`, `moveTo`, `setPosition`, `setScale`, `faceDirection`
- **Performance:** `setPose`, `setExpression`, `present`, `think`, `pointAt`, `emphasize`, `speak`, `stopSpeaking`
- Predefined stage positions: `left`, `center`, `right`, `offscreen_left`, `offscreen_right`.
- All methods append deterministic tweens to a paused GSAP timeline exposed on `window.__timelines[compositionId]`.

## Pose Mapping (14 Teaching Poses)

| Action | Asset |
| --- | --- |
| `introduce` | `poses/01_introduce.webp` |
| `present` | `poses/02_present.webp` |
| `explain` | `poses/03_explain.webp` |
| `point` | `poses/04_point_to_content.webp` |
| `emphasize` | `poses/05_emphasize.webp` |
| `compare` | `poses/06_compare.webp` |
| `list` | `poses/07_list.webp` |
| `think` | `poses/08_think.webp` |
| `solve` | `poses/09_solve.webp` |
| `realize` | `poses/10_realize.webp` |
| `warn` | `poses/11_warn_note.webp` |
| `summarize` | `poses/12_summarize.webp` |
| `celebrate` | `poses/13_encourage.webp` |
| `farewell` | `poses/14_sign_off.webp` |
| *(fallback)* | `turnaround/front.webp` |

## Expression Compatibility

The 12 assets in `expressions/*.webp` are full head-and-shoulder crops. They are allowed only in dedicated `closeup` and `reaction` modes — **never overlaid onto full-body poses**. In `full_body` mode, `ExpressionController` falls back to `pose_swap`.

## Mouth Animation Strategy

- Uses the **10 full-head mouth visemes** (`mouths/*.webp`) in dedicated `talking_head` mode driven by timestamped speech events (`MouthController.scheduleSpeechEvents`).
- Standalone mouth crops under `rig/mouths/*.webp` are flagged `overlayCompatible: false` because no matching blank base face exists.
- Does **not** claim phoneme-accurate lip-sync yet; Edge TTS / Whisper alignment will arrive in a later milestone.

## HyperFrames Rendering Commands

```powershell
# Render the 24s 1920x1080 character demo
npx --yes hyperframes@0.10.80 render renderer/compositions/character-demo/index.html -o outputs/character_demo.mp4

# Run renderer unit tests (Node.js built-in test runner)
node --test renderer/tests/characterEngine.test.mjs
```

## Known Visual Limitations

- `renderer/compositions/character-demo/index.html` loads GSAP from jsDelivr CDN (matching `renderer/index.html`); bundling a local copy of `gsap.min.js` is recommended for fully offline rendering.
- `poses/10_realize.webp` retains a tiny corner sliver at top-right; `expressions/01_neutral.webp` has a tiny bottom-corner sliver from its source card frame.
- Actual narration audio (Edge TTS), word-level lip-sync, and Playwright screenshot capture are deferred to later milestones.
