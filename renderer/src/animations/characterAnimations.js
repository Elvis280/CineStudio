/**
 * Reusable, restrained educational GSAP animation helpers.
 * All tweens are deterministic and timeline-seekable (no wall-clock timers or random values).
 */

export function slideEntrance(tl, selector, { fromX = -160, at = 0, duration = 0.7 } = {}) {
  return tl.fromTo(
    selector,
    { x: fromX, opacity: 0 },
    { x: 0, opacity: 1, duration, ease: "power3.out", immediateRender: false },
    at
  );
}

export function slideExit(tl, selector, { toX = -160, at = 0, duration = 0.6 } = {}) {
  return tl.to(selector, { x: toX, opacity: 0, duration, ease: "power2.in" }, at);
}

export function fadeEntrance(tl, selector, { at = 0, duration = 0.55 } = {}) {
  return tl.fromTo(
    selector,
    { opacity: 0, y: 18 },
    { opacity: 1, y: 0, duration, ease: "power2.out", immediateRender: false },
    at
  );
}

export function subtleIdle(tl, selector, { at = 0, cycles = 2, amplitude = 1.0, period = 1.4 } = {}) {
  return tl.to(
    selector,
    { rotation: amplitude, duration: period, yoyo: true, repeat: Math.max(0, cycles * 2 - 1), ease: "sine.inOut" },
    at
  );
}

export function emphasisBounce(tl, selector, { at = 0, lift = 18, duration = 0.44 } = {}) {
  return tl.to(
    selector,
    { y: -lift, duration: duration * 0.45, yoyo: true, repeat: 1, ease: "power2.out" },
    at
  );
}

export function gentleScale(tl, selector, { scale = 1.06, at = 0, duration = 0.5 } = {}) {
  return tl.to(selector, { scale, duration, ease: "power2.out" }, at);
}

export function thinkingPause(tl, selector, { at = 0, duration = 1.2 } = {}) {
  return tl.to(selector, { rotation: -1.4, duration: duration * 0.5, yoyo: true, repeat: 1, ease: "sine.inOut" }, at);
}

export function poseTransition(tl, selector, { at = 0, duration = 0.25 } = {}) {
  return tl.fromTo(
    selector,
    { scaleX: 1.03, scaleY: 0.97 },
    { scaleX: 1, scaleY: 1, duration, ease: "back.out(1.8)", immediateRender: false },
    at
  );
}

export function cameraCloseup(tl, cameraSelector, { scale = 1.55, x = 0, y = 140, at = 0, duration = 0.75 } = {}) {
  return tl.to(cameraSelector, { scale, x, y, duration, ease: "power2.inOut" }, at);
}

export function returnToFullBody(tl, cameraSelector, { at = 0, duration = 0.7 } = {}) {
  return tl.to(cameraSelector, { scale: 1, x: 0, y: 0, duration, ease: "power2.inOut" }, at);
}
