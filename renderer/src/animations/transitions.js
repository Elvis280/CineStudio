/**
 * Deterministic view transitions between full-body stage and talking-head close-up.
 */

export function crossFadeViews(tl, hideSelector, showSelector, { at = 0, duration = 0.3 } = {}) {
  tl.to(hideSelector, { opacity: 0, duration, ease: "power2.inOut" }, at);
  tl.fromTo(
    showSelector,
    { opacity: 0, scale: 0.94 },
    { opacity: 1, scale: 1, duration, ease: "power2.out", immediateRender: false },
    at + duration * 0.35
  );
}

export function highlightNode(tl, selector, { at = 0, accentColor = "#f59e0b", fillColor = "#fef3c7", duration = 0.45 } = {}) {
  return tl.to(
    selector,
    {
      borderColor: accentColor,
      backgroundColor: fillColor,
      scale: 1.06,
      duration,
      ease: "back.out(1.7)",
    },
    at
  );
}

export function unhighlightNode(tl, selector, { at = 0, borderColor = "#30343b", fillColor = "#fffdf7", duration = 0.35 } = {}) {
  return tl.to(
    selector,
    {
      borderColor,
      backgroundColor: fillColor,
      scale: 1,
      duration,
      ease: "power2.out",
    },
    at
  );
}
