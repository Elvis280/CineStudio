/**
 * Reusable mascot outro / sign-off template helper.
 */

export function applyMascotOutro(character, tl, { captionSelector, at = 0 } = {}) {
  character.setPose("farewell", { at });
  character.emphasize({ at: at + 0.25, duration: 0.45 });
  if (captionSelector) {
    tl.fromTo(
      captionSelector,
      { opacity: 0, y: 16 },
      { opacity: 1, y: 0, duration: 0.45, ease: "power2.out", immediateRender: false },
      at + 0.2
    );
  }
}
