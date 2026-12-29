/**
 * Reusable mascot intro template helper.
 */

export function applyMascotIntro(character, tl, { titleSelector, subtitleSelector, at = 0 } = {}) {
  character.enter({ from: "offscreen_left", to: "left", at, duration: 0.85, pose: "introduce" });
  if (titleSelector) {
    tl.fromTo(
      titleSelector,
      { opacity: 0, y: -26 },
      { opacity: 1, y: 0, duration: 0.65, ease: "power2.out", immediateRender: false },
      at + 0.15
    );
  }
  if (subtitleSelector) {
    tl.fromTo(
      subtitleSelector,
      { opacity: 0, y: 18 },
      { opacity: 1, y: 0, duration: 0.55, ease: "power2.out", immediateRender: false },
      at + 0.45
    );
  }
}
