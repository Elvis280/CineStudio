import test from 'node:test';
import assert from 'node:assert/strict';

import {
  buildStickmanSvg,
  STICKMAN_REQUIRED_GROUPS,
  STICKMAN_JOINTS,
  STICKMAN_LIMB_LENGTHS,
} from '../src/character/StickmanRig.js';
import { solveArmIK } from '../src/character/StickmanIK.js';
import { STICKMAN_EXPRESSIONS, resolveExpression } from '../src/character/StickmanExpressions.js';
import { STICKMAN_MOUTH_SHAPES, mapMouthState } from '../src/character/StickmanMouthController.js';
import { STICKMAN_ANIMATION_NAMES } from '../src/character/StickmanAnimations.js';
import { StickmanCharacter, STICKMAN_PROPS } from '../src/character/StickmanCharacter.js';
import {
  DEFAULT_CHARACTER_STYLE,
  createCharacter,
  resolveCharacterStyle,
} from '../src/character/CharacterFactory.js';
import { buildCompositionHtml } from '../src/engine/CompositionBuilder.js';

function createMockTimeline() {
  const calls = [];
  return {
    calls,
    set(target, vars, at) { calls.push({ op: 'set', target, vars, at }); return this; },
    to(target, vars, at) { calls.push({ op: 'to', target, vars, at }); return this; },
    fromTo(target, from, to, at) { calls.push({ op: 'fromTo', target, from, to, at }); return this; },
  };
}

test('character factory defaults to stickman and supports detailed_mascot', () => {
  assert.equal(DEFAULT_CHARACTER_STYLE, 'stickman');
  assert.equal(resolveCharacterStyle('unknown_style'), 'stickman');
  assert.equal(resolveCharacterStyle('detailed_mascot'), 'detailed_mascot');

  const sm = createCharacter(undefined, { timeline: createMockTimeline() });
  assert.equal(sm.style, 'stickman');
  assert.ok(sm instanceof StickmanCharacter);

  const dm = createCharacter('detailed_mascot', { timeline: createMockTimeline(), registry: { get: () => null } });
  assert.equal(dm.currentMode, 'full_body');
});

test('stickman SVG rig contains all required groups, anchors, and zero CDATA or raster images', () => {
  const svg = buildStickmanSvg();
  assert.ok(!svg.includes('<![CDATA['));
  assert.ok(!svg.includes('<image'));
  assert.ok(svg.includes('data-character-style="stickman"'));
  for (const id of STICKMAN_REQUIRED_GROUPS) {
    assert.ok(svg.includes(`id="${id}"`), `Missing group id=${id}`);
  }
  assert.ok(STICKMAN_LIMB_LENGTHS.rightUpperArm > 100);
  assert.ok(STICKMAN_LIMB_LENGTHS.rightForearm > 100);
  assert.ok(STICKMAN_JOINTS.shoulderRight.x === 400);
});

test('analytical two-bone IK points accurately and clamps unreachable targets safely', () => {
  const reachable = solveArmIK(620, 480, 'right');
  assert.equal(reachable.clamped, false);
  assert.ok(Number.isFinite(reachable.shoulderRotation));
  assert.ok(Number.isFinite(reachable.elbowRotation));

  const unreachable = solveArmIK(5000, -4000, 'right');
  assert.equal(unreachable.clamped, true);
  assert.ok(unreachable.distance > unreachable.maxReach);
  assert.ok(Number.isFinite(unreachable.shoulderRotation));
});

test('expressions, mouth shapes, props, and deterministic timeline seeking work cleanly', () => {
  assert.equal(Object.keys(STICKMAN_EXPRESSIONS).length, 10);
  assert.equal(STICKMAN_MOUTH_SHAPES.length, 8);
  assert.equal(STICKMAN_ANIMATION_NAMES.length, 19);
  assert.equal(resolveExpression('not_real').name, 'neutral');
  assert.equal(mapMouthState('slightly_open'), 'small_open');
  assert.equal(mapMouthState('puckered'), 'rounded');
  assert.ok(STICKMAN_PROPS.laptop && STICKMAN_PROPS.magnifying_glass);

  const tl = createMockTimeline();
  const sm = new StickmanCharacter({ timeline: tl });
  sm.enter({ at: 0 });
  sm.wave(0.6);
  sm.pointAt(1200, 450, { at: 2.0 });
  sm.think(4.0);
  sm.walk({ at: 5.5, toX: 140, duration: 1.2, steps: 4 });
  sm.showProp('right', 3.0);
  sm.hideProp('right', 4.5);
  sm.speakEvents([
    { start_seconds: 1.0, state: 'wide_open' },
    { start_seconds: 1.4, state: 'rest' },
  ]);
  sm.signOff(7.0);

  // Every rotation tween must carry an explicit svgOrigin pivot for deterministic seeking
  for (const c of tl.calls) {
    if (c.vars && 'rotation' in c.vars) {
      assert.ok(typeof c.vars.svgOrigin === 'string' && c.vars.svgOrigin.includes(' '),
        `Missing svgOrigin on ${c.target} at ${c.at}`);
    }
  }
});

test('composition builder uses stickman by default and supports detailed_mascot', () => {
  const smOut = buildCompositionHtml({
    compositionId: 'sm-test',
    scenes: [{ scene_id: 's1', template: 'mascot_intro', title: 'Hi', video_start_seconds: 0, duration_seconds: 3 }],
    totalDurationSeconds: 3,
  });
  assert.ok(smOut.html.includes('data-character-style="stickman"'));
  assert.ok(smOut.html.includes('id="stickman-svg"'));

  const dmOut = buildCompositionHtml({
    compositionId: 'dm-test',
    characterStyle: 'detailed_mascot',
    mascotSvgMarkup: '<svg id="doodle-mascot"></svg>',
    scenes: [{ scene_id: 's1', template: 'mascot_intro', title: 'Hi', video_start_seconds: 0, duration_seconds: 3 }],
    totalDurationSeconds: 3,
  });
  assert.ok(dmOut.html.includes('data-character-style="detailed_mascot"'));
  assert.ok(dmOut.html.includes('id="doodle-mascot"'));
});
