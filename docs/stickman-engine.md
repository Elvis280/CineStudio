# Procedural Stickman Character Engine (`docs/stickman-engine.md`)

## Overview
Milestone 6.1 introduces a fully procedural, black-and-white hand-drawn SVG stickman character engine as the **default** RepoSketch mascot (`character_style: "stickman"`), while preserving the detailed mascot (`character_style: "detailed_mascot"`) for backward compatibility.

No static pose images or embedded rasters are required.

## Character Style Selection
Implemented in `renderer/src/character/CharacterFactory.js`:
```js
import { createCharacter, buildCharacterMarkup } from './renderer/src/character/CharacterFactory.js';

// Default procedural stickman
const stickman = createCharacter('stickman', { timeline });

// Legacy detailed mascot (preserved)
const mascot = createCharacter('detailed_mascot', { timeline, registry });
```
`CompositionBuilder.buildCompositionHtml({ characterStyle: 'stickman' })` defaults to `'stickman'` and emits `data-character-style="stickman"`.

## SVG Rig Anatomy (`StickmanRig.js`)
Normalized `800×1200` coordinate system matching the user's hand-drawn reference (messy diagonal-hatched hair, round head, oval eyes, expressive eyebrows, minimal mouth, thin stick torso/limbs, rounded oval hands, oval shoes, motion marks, and pencil-hatch ground shadow).

Independently controllable groups: `sm-root`, `sm-shadow`, `sm-legs`, `sm-leg-left-upper`, `sm-leg-left-lower`, `sm-foot-left`, `sm-leg-right-upper`, `sm-leg-right-lower`, `sm-foot-right`, `sm-upper-body`, `sm-torso`, `sm-arm-left-upper`, `sm-arm-left-forearm`, `sm-hand-left`, `sm-prop-left`, `sm-arm-right-upper`, `sm-arm-right-forearm`, `sm-hand-right`, `sm-prop-right`, `sm-motion-marks`, `sm-head`, `sm-hair`, `sm-eyes`, `sm-eyebrows`, `sm-mouths`.

## Available Animations (`StickmanCharacter.js`, `StickmanAnimations.js`)
- `idle`, `wave`, `enter`, `exit`, `walk`
- `pointLeft`, `pointRight`, `pointAt(targetX, targetY, options)`
- `present`, `explain`, `compare`, `think`, `shrug`, `emphasize`, `warn`, `realize`, `celebrate`, `sit`, `write`, `signOff`

Every rotation tween includes an explicit `svgOrigin` pivot so direct timestamp seeking produces identical poses to sequential playback.

## Target-Based Pointing (`StickmanIK.js`)
`solveArmIK(tx, ty, arm)` computes analytical two-bone inverse kinematics relative to the character's rest arm pose. Targets beyond `maxReach` or inside `minReach` are safely clamped (`clamped: true`) with zero limb stretching.

## Expressions & Speech Mouth Shapes
- **10 procedural expressions (`StickmanExpressions.js`):** `neutral`, `happy`, `thinking`, `confused`, `surprised`, `concerned`, `excited`, `focused`, `confident`, `satisfied` (brows, mouth, head tilt, eye gaze, blinking).
- **8 procedural mouth shapes (`StickmanMouthController.js`):** `rest`, `closed`, `small_open`, `wide_open`, `rounded`, `stretched`, `teeth_visible`, `smile`. Uses existing approximate `MouthEvent` timing schedules (not phoneme-accurate lip-sync).

## Prop Attachments
Hand anchors (`sm-prop-left`, `sm-prop-right`) support revealing/hiding local doodle SVGs (`laptop`, `document`, `pencil`, `magnifying_glass`, `light_bulb`, `warning`) via `showProp(hand, at)` and `hideProp(hand, at)`.

## Rendering Instructions
```powershell
npx --yes hyperframes@0.10.80 render renderer -c compositions/stickman-demo/index.html -o outputs/stickman_demo.mp4
```

## Limitations
- Speech mouth animation is heuristic/approximate, not phoneme-accurate lip-sync.
- Targets outside arm reach clamp cleanly along the pointing ray rather than stepping automatically toward far targets.
