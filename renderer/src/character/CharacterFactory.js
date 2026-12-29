/**
 * Character Factory (Milestone 6.1).
 * Defaults to `stickman` while preserving `detailed_mascot` for backward compatibility.
 */

import { CharacterController } from './CharacterController.js';
import { StickmanCharacter } from './StickmanCharacter.js';
import { buildStickmanSvg } from './StickmanRig.js';

export const CHARACTER_STYLES = Object.freeze(['stickman', 'detailed_mascot']);
export const DEFAULT_CHARACTER_STYLE = 'stickman';

export function resolveCharacterStyle(style) {
  const s = String(style || DEFAULT_CHARACTER_STYLE).toLowerCase().trim();
  return CHARACTER_STYLES.includes(s) ? s : DEFAULT_CHARACTER_STYLE;
}

export function createCharacter(style, opts = {}) {
  const resolved = resolveCharacterStyle(style);
  if (resolved === 'detailed_mascot') {
    return new CharacterController(opts);
  }
  return new StickmanCharacter(opts);
}

export function buildCharacterMarkup(style, opts = {}) {
  const resolved = resolveCharacterStyle(style);
  if (resolved === 'detailed_mascot') {
    return opts.detailedMascotMarkup || '';
  }
  return buildStickmanSvg({
    idPrefix: opts.idPrefix || '',
    svgId: opts.svgId || 'stickman-svg',
    className: opts.className || 'rs-stickman',
  });
}
