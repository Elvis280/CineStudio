/**
 * Deterministic paused GSAP timeline factory compatible with HyperFrames seeking.
 */

export function createCompositionTimeline(compositionId = "main", gsapInstance = globalThis.gsap) {
  if (!gsapInstance) {
    throw new Error("GSAP must be loaded before creating a composition timeline.");
  }
  const tl = gsapInstance.timeline({ paused: true });
  if (typeof globalThis.window !== "undefined") {
    globalThis.window.__timelines = globalThis.window.__timelines || {};
    globalThis.window.__timelines[compositionId] = tl;
  }
  return tl;
}
