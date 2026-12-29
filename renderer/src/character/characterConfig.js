/**
 * Canonical configuration for RepoSketch character staging, poses, expressions, and mouths.
 * Pure ES module (no DOM or network dependencies) so it can be unit-tested in Node.js.
 */

export const STAGE_WIDTH = 1920;
export const STAGE_HEIGHT = 1080;

/** Predefined character horizontal stage positions (center X of mascot box). */
export const CHARACTER_POSITIONS = Object.freeze({
  left: { x: 340, y: 0, baselineY: 1010 },
  center: { x: 960, y: 0, baselineY: 1010 },
  right: { x: 1580, y: 0, baselineY: 1010 },
  offscreen_left: { x: -420, y: 0, baselineY: 1010 },
  offscreen_right: { x: 2340, y: 0, baselineY: 1010 },
  offscreen: { x: -420, y: 0, baselineY: 1010 },
});

/** Idle fallback asset when no teaching pose matches. */
export const IDLE_POSE_ASSET_ID = "turnaround.front";

/** Required mapping from storyboard actions to the 14 teaching pose assets. */
export const ACTION_TO_POSE_ASSET = Object.freeze({
  introduce: "poses.01_introduce",
  present: "poses.02_present",
  explain: "poses.03_explain",
  point: "poses.04_point_to_content",
  emphasize: "poses.05_emphasize",
  compare: "poses.06_compare",
  list: "poses.07_list",
  think: "poses.08_think",
  solve: "poses.09_solve",
  realize: "poses.10_realize",
  warn: "poses.11_warn_note",
  summarize: "poses.12_summarize",
  celebrate: "poses.13_encourage",
  farewell: "poses.14_sign_off",
  // Helpful aliases
  idle: IDLE_POSE_ASSET_ID,
  welcome: "poses.01_introduce",
  enter: "poses.01_introduce",
  exit: "poses.14_sign_off",
  sign_off: "poses.14_sign_off",
  pointAt: "poses.04_point_to_content",
  highlight: "poses.05_emphasize",
  encourage: "poses.13_encourage",
  aha: "poses.10_realize",
});

/**
 * 12 facial expression assets are full head-and-shoulder crops.
 * They are ONLY compatible with dedicated close-up / reaction modes (never overlaid on full-body poses).
 */
export const EXPRESSION_ASSETS = Object.freeze({
  neutral: "expressions.01_neutral",
  happy: "expressions.02_happy",
  thinking: "expressions.03_thinking",
  confused: "expressions.04_confused",
  surprised: "expressions.05_surprised",
  excited: "expressions.06_excited",
  confident: "expressions.07_confident",
  concerned: "expressions.08_concerned",
  frustrated: "expressions.09_frustrated",
  focused: "expressions.10_focused",
  satisfied: "expressions.11_satisfied",
  realization: "expressions.12_realization",
});

export const EXPRESSION_COMPATIBILITY = Object.freeze({
  full_body: Object.freeze({ allowed: false, fallbackMode: "pose_swap" }),
  closeup: Object.freeze({ allowed: true, fallbackMode: null }),
  reaction: Object.freeze({ allowed: true, fallbackMode: null }),
  talking_head: Object.freeze({ allowed: false, fallbackMode: "mouth_viseme" }),
});

/**
 * 10 full-head mouth assets used in talking-head mode.
 * Standalone `rig_mouths/*` overlays are intentionally NOT used until a matching blank base face exists.
 */
export const MOUTH_STATE_ASSETS = Object.freeze({
  rest: "mouths.01_rest",
  closed: "mouths.02_closed",
  wide_open: "mouths.03_wide_open",
  wide_stretched: "mouths.04_wide_stretched",
  small_open: "mouths.05_slightly_open",
  slightly_open: "mouths.05_slightly_open",
  rounded: "mouths.06_rounded",
  puckered: "mouths.07_puckered",
  teeth_visible: "mouths.08_teeth_lower_lip",
  teeth_lower_lip: "mouths.08_teeth_lower_lip",
  teeth_together: "mouths.09_teeth_together",
  tongue_visible: "mouths.10_tongue_visible",
});

/** RepoSketch visual palette matching renderer/index.html aesthetic. */
export const THEME = Object.freeze({
  paper: "#faf7ed",
  dot: "#d4d0c5",
  ink: "#30343b",
  teal: "#1a535c",
  tealLight: "#2a7f86",
  accent: "#f59e0b",
  accentSoft: "#fde68a",
  cardBg: "#fffdf7",
});
