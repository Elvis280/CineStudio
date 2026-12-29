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
  teeth_together: 'teeth_visible',
  teeth_lower_lip: 'teeth_visible',
  smile: 'smile',
});

export function mapMouthState(state) {
  const key = String(state || 'rest').toLowerCase().trim();
  return VISEME_TO_SHAPE[key] || 'rest';
}

export class StickmanMouthController {
  constructor(timeline, { idPrefix = '' } = {}) {
    this.timeline = timeline;
    this.idPrefix = idPrefix;
  }

  _sel(shape) {
    return `#${this.idPrefix}sm-mouth-${shape}`;
  }

  setMouth(shape, at = 0) {
    const target = mapMouthState(shape);
    for (const s of STICKMAN_MOUTH_SHAPES) {
      this.timeline.set(this._sel(s), { opacity: s === target ? 1 : 0 }, at);
    }
    return target;
  }

  applyEvents(events = [], { offsetSeconds = 0 } = {}) {
    const scheduled = [];
    for (const ev of events) {
      const t = Number((offsetSeconds + Number(ev.start_seconds ?? ev.at ?? 0)).toFixed(3));
      const shape = this.setMouth(ev.state || ev.shape || 'rest', t);
      scheduled.push({ at: t, shape });
    }
    return scheduled;
  }
}
