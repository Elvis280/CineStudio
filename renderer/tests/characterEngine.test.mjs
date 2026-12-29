import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import { CharacterAssetRegistry } from "../src/character/CharacterAssetRegistry.js";
import { CharacterController } from "../src/character/CharacterController.js";
import { ACTION_TO_POSE_ASSET, IDLE_POSE_ASSET_ID } from "../src/character/characterConfig.js";
import { ExpressionController } from "../src/character/ExpressionController.js";
import { MouthController } from "../src/character/MouthController.js";
import { PoseController } from "../src/character/PoseController.js";

const RENDERER_ROOT = path.resolve(import.meta.dirname, "..");
const REGISTRY_PATH = path.join(RENDERER_ROOT, "assets/character/rig/asset_registry.json");

function loadRegistry() {
  const raw = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf-8"));
  return new CharacterAssetRegistry(raw);
}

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

test("asset registry validates all active assets with zero deleted rig/parts references", () => {
  const reg = loadRegistry();
  assert.ok(reg.size >= 52);
  const result = reg.validate({
    existsFn: (relPath) => fs.existsSync(path.join(RENDERER_ROOT, relPath)),
  });
  assert.equal(result.valid, true, JSON.stringify(result.errors));
  assert.equal(result.warnings.length, 0, JSON.stringify(result.warnings));
});

test("missing asset lookup degrades gracefully to fallback", () => {
  const reg = new CharacterAssetRegistry({
    assets: {
      "turnaround.front": {
        id: "turnaround.front",
        path: "assets/character/turnaround/front.webp",
        category: "turnaround",
        width: 1024,
        height: 1536,
      },
    },
  });
  assert.equal(reg.getPath("poses.missing"), null);
  assert.equal(reg.getPath("poses.missing", "turnaround.front"), "assets/character/turnaround/front.webp");
});

test("pose mapping covers all 14 required storyboard actions and falls back to idle", () => {
  const reg = loadRegistry();
  const pose = new PoseController(reg);
  const required = [
    "introduce", "present", "explain", "point", "emphasize", "compare", "list",
    "think", "solve", "realize", "warn", "summarize", "celebrate", "farewell",
  ];
  for (const action of required) {
    const resolved = pose.resolvePoseAsset(action);
    assert.equal(resolved.usedFallback, false, `Action '${action}' should map directly`);
    assert.equal(resolved.assetId, ACTION_TO_POSE_ASSET[action]);
  }
  const unknown = pose.resolvePoseAsset("backflip_unsupported");
  assert.equal(unknown.usedFallback, true);
  assert.equal(unknown.assetId, IDLE_POSE_ASSET_ID);
});

test("character baseline anchors prevent vertical jumping", () => {
  const reg = loadRegistry();
  const pose = new PoseController(reg);
  const p1 = reg.get("poses.01_introduce");
  const p2 = reg.get("poses.08_think");
  const diff = Math.abs(pose.computeBaselineOffset(p1, 690) - pose.computeBaselineOffset(p2, 690));
  assert.ok(diff <= 2, `Expected baseline offset diff <= 2px, got ${diff}px`);
});

test("expression compatibility blocks full-body overlay and allows closeup/reaction", () => {
  const reg = loadRegistry();
  const expr = new ExpressionController(reg);
  const full = expr.resolveExpression("happy", { mode: "full_body" });
  assert.equal(full.compatible, false);
  assert.equal(full.fallbackMode, "pose_swap");

  const close = expr.resolveExpression("thinking", { mode: "closeup" });
  assert.equal(close.compatible, true);
  assert.equal(close.assetId, "expressions.03_thinking");
});

test("mouth controller schedules deterministic visemes and returns to rest", () => {
  const reg = loadRegistry();
  const mouth = new MouthController(reg);
  const tl = createFakeTimeline();
  const applied = mouth.scheduleSpeechEvents(
    tl,
    [
      { time: 0.2, state: "small_open", duration: 0.2 },
      { time: 0.5, state: "wide_open", duration: 0.25 },
      { time: 0.8, state: "unknown_viseme", duration: 0.2 },
    ],
    { layerSelectorFn: (id) => `#${id}`, startTime: 1.0 }
  );
  assert.equal(applied.length, 4);
  assert.equal(applied[0].assetId, "mouths.05_slightly_open");
  assert.equal(applied[1].assetId, "mouths.03_wide_open");
  assert.equal(applied[2].assetId, "mouths.01_rest");
  assert.equal(applied[3].state, "rest");
  assert.ok(tl.ops.length > 0);
});

test("CharacterController constructs deterministic GSAP timeline actions", () => {
  const reg = loadRegistry();
  const tl1 = createFakeTimeline();
  const tl2 = createFakeTimeline();
  const opts = (tl) => ({
    registry: reg,
    timeline: tl,
    poseLayerSelector: (id) => `#p-${id}`,
    expressionLayerSelector: (id) => `#e-${id}`,
    mouthLayerSelector: (id) => `#m-${id}`,
    allPoseIds: ["poses.01_introduce", "poses.02_present", "poses.04_point_to_content"],
    allExpressionIds: [],
    allMouthIds: [],
  });
  const c1 = new CharacterController(opts(tl1));
  const c2 = new CharacterController(opts(tl2));
  [c1, c2].forEach((c) => {
    c.enter({ at: 0, duration: 0.8, pose: "introduce" });
    c.present({ at: 2.0 });
    c.pointAt({ at: 4.0 });
    c.emphasize({ at: 5.0 });
    c.exit({ at: 7.0 });
  });
  assert.deepEqual(tl1.ops, tl2.ops);
});
