/**
 * Hand-drawn SVG arrow and annotation reveal helpers.
 */

export function drawSvgPath(tl, selector, { at = 0, duration = 0.55 } = {}) {
  return tl.fromTo(
    selector,
    { opacity: 0, strokeDashoffset: 300 },
    { opacity: 1, strokeDashoffset: 0, duration, ease: "power2.out", immediateRender: false },
    at
  );
}

export function revealBadge(tl, selector, { at = 0, duration = 0.4 } = {}) {
  return tl.fromTo(
    selector,
    { opacity: 0, scale: 0.8, y: 12 },
    { opacity: 1, scale: 1, y: 0, duration, ease: "back.out(1.9)", immediateRender: false },
    at
  );
}
