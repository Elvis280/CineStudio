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
import { buildCompositionHtml } from '../src/engine/CompositionBuilder.js';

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

test('one presenter composition uses the procedural SVG and authored expression and viseme states', () => {
  assert.equal(Object.keys(STICKMAN_EXPRESSIONS).length, 10);
  assert.equal(STICKMAN_MOUTH_SHAPES.length, 8);
  assert.equal(STICKMAN_ANIMATION_NAMES.length, 19);
  assert.equal(resolveExpression('not_real').name, 'neutral');
  assert.equal(mapMouthState('slightly_open'), 'small_open');
  assert.equal(mapMouthState('puckered'), 'rounded');
  const output = buildCompositionHtml({compositionId:'stickman', totalDurationSeconds:3,
    scenes:[{scene_id:'intro',template:'mascot_intro',title:'Hi',video_start_seconds:0,duration_seconds:3}]});
  assert.ok(output.html.includes('data-character-style="stickman"'));
  assert.ok(output.html.includes('id="stickman-svg"'));
  assert.ok(output.html.includes('sm-prop-pointer'));
});
