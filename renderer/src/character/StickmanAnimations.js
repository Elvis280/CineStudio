/**
 * Procedural Teaching Gesture Library for Stickman (Milestone 6.1).
 * Every rotation tween includes an explicit svgOrigin pivot so HyperFrames
 * seeking produces identical poses sequentially and via direct timestamp seek.
 */

import { pivotStr } from './StickmanRig.js';

export const STICKMAN_ANIMATION_NAMES = Object.freeze([
  'idle', 'wave', 'enter', 'exit', 'walk',
  'pointLeft', 'pointRight', 'present', 'explain', 'compare',
  'think', 'shrug', 'emphasize', 'warn', 'realize',
  'celebrate', 'sit', 'write', 'signOff',
]);

export function registerStickmanPose(tl, sel, pose, at, duration = 0.35, ease = 'power2.out') {
  const rot = (id, pivot, deg) => {
    tl.to(sel(id), { rotation: deg, svgOrigin: pivotStr(pivot), duration, ease }, at);
  };
  if (pose.upperBody !== undefined) rot('sm-upper-body', 'hip', pose.upperBody);
  if (pose.head !== undefined) rot('sm-head', 'neck', pose.head);
  if (pose.armL !== undefined) rot('sm-arm-left-upper', 'shoulderLeft', pose.armL);
  if (pose.elbowL !== undefined) rot('sm-arm-left-forearm', 'elbowLeft', pose.elbowL);
  if (pose.armR !== undefined) rot('sm-arm-right-upper', 'shoulderRight', pose.armR);
  if (pose.elbowR !== undefined) rot('sm-arm-right-forearm', 'elbowRight', pose.elbowR);
  if (pose.legL !== undefined) rot('sm-leg-left-upper', 'hip', pose.legL);
  if (pose.kneeL !== undefined) rot('sm-leg-left-lower', 'kneeLeft', pose.kneeL);
  if (pose.legR !== undefined) rot('sm-leg-right-upper', 'hip', pose.legR);
  if (pose.kneeR !== undefined) rot('sm-leg-right-lower', 'kneeRight', pose.kneeR);
}

export const POSE_PRESETS = Object.freeze({
  neutral:    { upperBody: 0,  head: 0,  armL: -18, elbowL: -26, armR: -6,  elbowR: 16,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  pointLeft:  { upperBody: -5, head: -6, armL: 48,  elbowL: -18, armR: -18, elbowR: 20,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  pointRight: { upperBody: 5,  head: 5,  armL: -28, elbowL: -34, armR: -18, elbowR: 34,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  present:    { upperBody: 3,  head: 2,  armL: -24, elbowL: -38, armR: -14, elbowR: 24,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  explain:    { upperBody: 3,  head: 4,  armL: -34, elbowL: -46, armR: -10, elbowR: 22,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  compare:    { upperBody: 0,  head: 0,  armL: -36, elbowL: -24, armR: 14,  elbowR: 28,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  think:      { upperBody: -2, head: -8, armL: -22, elbowL: -42, armR: 24,  elbowR: -20, legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  shrug:      { upperBody: 0,  head: 6,  armL: -32, elbowL: -40, armR: 22,  elbowR: -22, legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  emphasize:  { upperBody: 5,  head: 3,  armL: -28, elbowL: -30, armR: -22, elbowR: 18,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  warn:       { upperBody: -2, head: -4, armL: -18, elbowL: -28, armR: -26, elbowR: 12,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  realize:    { upperBody: 0,  head: -6, armL: -28, elbowL: -44, armR: -32, elbowR: -8,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
  sit:        { upperBody: 0,  head: 0,  armL: 12,  elbowL: -32, armR: 18,  elbowR: 34,  legL: -58, kneeL: 64, legR: -56, kneeR: 62 },
  write:      { upperBody: 8,  head: 6,  armL: -20, elbowL: -30, armR: 16,  elbowR: 28,  legL: 0,   kneeL: 0,  legR: 0,   kneeR: 0 },
});
