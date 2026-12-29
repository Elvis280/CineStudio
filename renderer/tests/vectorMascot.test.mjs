import assert from "node:assert/strict";
import test from "node:test";

import {
  BROW_IDS,
  MOUTH_IDS,
  VECTOR_PIVOTS,
  VectorMascotController,
} from "../src/character/VectorMascot.js";

function createFakeTimeline() {
  const ops = [];
  return {
    ops,
    set(sel, vars, at) {
      ops.push({ type: "set", sel, vars, at });
      return this;
    },
    to(sel, vars, at) {
      ops.push({ type: "to", sel, vars, at });
      return this;
    },
    fromTo(sel, fromVars, toVars, at) {
      ops.push({ type: "fromTo", sel, fromVars, toVars, at });
      return this;
    },
  };
}

test("VectorMascotController requires a timeline", () => {
  assert.throws(() => new VectorMascotController({}), /requires a GSAP timeline/);
});

test("every rotation tween includes an explicit svgOrigin pivot", () => {
  const tl = createFakeTimeline();
  const mascot = new VectorMascotController({ timeline: tl });

  mascot
    .enter(0.1)
    .startBreathing(0.1, { totalDuration: 22 })
    .wave(0.8)
    .point(8.5)
    .think(12.2)
    .farewell(19.2)
    .resetPose(21.5);

  const rotationOps = tl.ops.filter((op) => op.vars && "rotation" in op.vars);
  assert.ok(rotationOps.length >= 10, `expected >=10 rotation tweens, got ${rotationOps.length}`);
  for (const op of rotationOps) {
    assert.ok(
      typeof op.vars.svgOrigin === "string" && /^\d+ \d+$/.test(op.vars.svgOrigin),
      `missing valid svgOrigin on ${op.sel}: ${JSON.stringify(op.vars)}`,
    );
  }
});

test("setMouth and setBrows activate exactly one shape and fall back safely", () => {
  const tl = createFakeTimeline();
  const mascot = new VectorMascotController({ timeline: tl });

  mascot.setMouth("#mouth-talking", 1.0);
  const mouthOps = tl.ops.filter((op) => MOUTH_IDS.includes(op.sel));
  assert.equal(mouthOps.length, MOUTH_IDS.length);
  assert.equal(mouthOps.filter((op) => op.vars.opacity === 1).length, 1);
  assert.equal(mouthOps.find((op) => op.sel === "#mouth-talking").vars.opacity, 1);

  tl.ops.length = 0;
  mascot.setMouth("#invalid", 2.0);
  assert.equal(tl.ops.find((op) => op.sel === MOUTH_IDS[0]).vars.opacity, 1);

  tl.ops.length = 0;
  mascot.setBrows("thinking", 3.0);
  const browOps = tl.ops.filter((op) => BROW_IDS.includes(op.sel));
  assert.equal(browOps.filter((op) => op.vars.opacity === 1).length, 1);
  assert.equal(browOps.find((op) => op.sel === "#brows-thinking").vars.opacity, 1);
});

test("blink toggles eyes-open and eyes-closed cleanly with optional prefix", () => {
  const tl = createFakeTimeline();
  const mascot = new VectorMascotController({ timeline: tl, idPrefix: "cu-" });

  mascot.blink(16.0);
  assert.deepEqual(
    tl.ops.map((op) => [op.sel, op.vars.opacity, op.at]),
    [
      ["#cu-eyes-open", 0, 16.0],
      ["#cu-eyes-closed", 1, 16.0],
      ["#cu-eyes-open", 1, 16.14],
      ["#cu-eyes-closed", 0, 16.14],
    ],
  );
  assert.equal(VECTOR_PIVOTS.head, "400 488");
});
