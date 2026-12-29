/**
 * Procedural Facial Expressions for the Stickman Character (Milestone 6.1).
 * Uses SVG geometry & transforms rather than external raster assets.
 */

export const STICKMAN_EXPRESSIONS = Object.freeze({
  neutral:   { brow: 'neutral',   mouth: 'rest',          headTilt: 0,  gazeX: 0,  gazeY: 0 },
  happy:     { brow: 'neutral',   mouth: 'smile',         headTilt: 2,  gazeX: 0,  gazeY: 0 },
  thinking:  { brow: 'thinking',  mouth: 'rest',          headTilt: -6, gazeX: 4,  gazeY: -6 },
  confused:  { brow: 'thinking',  mouth: 'stretched',     headTilt: 7,  gazeX: -3, gazeY: -2 },
  surprised: { brow: 'raised',    mouth: 'rounded',       headTilt: -2, gazeX: 0,  gazeY: -4 },
  concerned: { brow: 'concerned', mouth: 'closed',        headTilt: -4, gazeX: 0,  gazeY: 2 },
  excited:   { brow: 'raised',    mouth: 'wide_open',     headTilt: 4,  gazeX: 0,  gazeY: -2 },
  focused:   { brow: 'focused',   mouth: 'rest',          headTilt: 0,  gazeX: 5,  gazeY: 0 },
  confident: { brow: 'neutral',   mouth: 'teeth_visible', headTilt: 3,  gazeX: 0,  gazeY: 0 },
  satisfied: { brow: 'neutral',   mouth: 'closed',        headTilt: 2,  gazeX: 0,  gazeY: 1 },
});

export const BROW_GROUPS = Object.freeze([
  'sm-brow-neutral',
  'sm-brow-raised',
  'sm-brow-thinking',
  'sm-brow-concerned',
  'sm-brow-focused',
]);

export function resolveExpression(name) {
  const key = String(name || 'neutral').toLowerCase().trim();
  return { name: STICKMAN_EXPRESSIONS[key] ? key : 'neutral', ...(STICKMAN_EXPRESSIONS[key] || STICKMAN_EXPRESSIONS.neutral) };
}
