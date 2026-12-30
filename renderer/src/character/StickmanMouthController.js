/**
 * Procedural Speech Mouth Controller for Stickman (Milestone 6.1).
 * Reuses approximate MouthEvent schedules and returns to rest during silence.
 * Not phoneme-accurate lip-sync.
 */

export const STICKMAN_MOUTH_SHAPES = Object.freeze([
  'rest',
  'closed',
  'small_open',
  'wide_open',
  'rounded',
  'stretched',
  'teeth_visible',
  'smile',
]);

const VISEME_TO_SHAPE = Object.freeze({
  rest: 'rest',
  closed: 'closed',
  slightly_open: 'small_open',
  small_open: 'small_open',
  wide_open: 'wide_open',
  rounded: 'rounded',
  puckered: 'rounded',
  wide_stretched: 'stretched',
  stretched: 'stretched',
  teeth_visible: 'teeth_visible',
  teeth: 'teeth_visible',
  tongue: 'small_open',
  teeth_together: 'teeth_visible',
  teeth_lower_lip: 'teeth_visible',
  smile: 'smile',
});

export function mapMouthState(state) {
  const key = String(state || 'rest').toLowerCase().trim();
  return VISEME_TO_SHAPE[key] || 'rest';
}
