/**
 * Analytical Two-Bone Inverse Kinematics for Stickman Arms (Milestone 6.1).
 * Safely clamps unreachable targets without stretching limbs or breaking joints.
 */

import { STICKMAN_JOINTS, STICKMAN_LIMB_LENGTHS } from './StickmanRig.js';

function radToDeg(r) {
  return (r * 180) / Math.PI;
}

function normalizeDeg(deg) {
  let d = deg % 360;
  if (d > 180) d -= 360;
  if (d < -180) d += 360;
  return Number(d.toFixed(2));
}

function angleBetween(from, to) {
  return Math.atan2(to.y - from.y, to.x - from.x);
}

/**
 * Solve relative shoulder & elbow rotation deltas (degrees) in rig SVG space
 * so the chosen arm points toward target (tx, ty) without stretching.
 *
 * @param {number} tx - Target X in character local SVG coordinates (0..800)
 * @param {number} ty - Target Y in character local SVG coordinates (0..1200)
 * @param {'right'|'left'} [arm='right']
 */
export function solveArmIK(tx, ty, arm = 'right') {
  const isRight = arm !== 'left';
  const shoulder = isRight ? STICKMAN_JOINTS.shoulderRight : STICKMAN_JOINTS.shoulderLeft;
  const elbowRest = isRight ? STICKMAN_JOINTS.elbowRight : STICKMAN_JOINTS.elbowLeft;
  const wristRest = isRight ? STICKMAN_JOINTS.wristRight : STICKMAN_JOINTS.wristLeft;
  const L1 = isRight ? STICKMAN_LIMB_LENGTHS.rightUpperArm : STICKMAN_LIMB_LENGTHS.leftUpperArm;
  const L2 = isRight ? STICKMAN_LIMB_LENGTHS.rightForearm : STICKMAN_LIMB_LENGTHS.leftForearm;

  const dx = tx - shoulder.x;
  const dy = ty - shoulder.y;
  const rawDist = Math.hypot(dx, dy) || 0.001;
  const maxReach = (L1 + L2) * 0.99;
  const minReach = Math.max(12, Math.abs(L1 - L2) * 1.05);
  const clamped = rawDist > maxReach || rawDist < minReach;
  const d = Math.min(maxReach, Math.max(minReach, rawDist));

  // Target angle from shoulder
  const targetAngle = Math.atan2(dy, dx);
  // Law of cosines
  const cosShoulder = Math.max(-1, Math.min(1, (L1 * L1 + d * d - L2 * L2) / (2 * L1 * d)));
  const cosElbow = Math.max(-1, Math.min(1, (L1 * L1 + L2 * L2 - d * d) / (2 * L1 * L2)));
  const bendDir = isRight ? 1 : -1;
  const upperAbs = targetAngle + bendDir * Math.acos(cosShoulder);
  const elbowInterior = Math.acos(cosElbow);
  const forearmAbs = upperAbs - bendDir * (Math.PI - elbowInterior);

  const restUpperAbs = angleBetween(shoulder, elbowRest);
  const restForearmAbs = angleBetween(elbowRest, wristRest);

  return {
    arm,
    shoulderRotation: normalizeDeg(radToDeg(upperAbs - restUpperAbs)),
    elbowRotation: normalizeDeg(radToDeg((forearmAbs - upperAbs) - (restForearmAbs - restUpperAbs))),
    clamped,
    distance: Number(rawDist.toFixed(1)),
    maxReach: Number(maxReach.toFixed(1)),
    directionAngleDeg: normalizeDeg(radToDeg(targetAngle)),
  };
}
