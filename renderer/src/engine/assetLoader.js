/**
 * Asset preloader helper that never throws on missing optional assets.
 */

export function preloadImages(doc = globalThis.document) {
  if (!doc) return Promise.resolve({ loaded: 0, missing: [] });
  const imgs = Array.from(doc.querySelectorAll("img"));
  const missing = [];
  const tasks = imgs.map(
    (img) =>
      new Promise((resolve) => {
        if (img.complete) {
          if (img.naturalWidth === 0) missing.push(img.getAttribute("src"));
          return resolve();
        }
        img.addEventListener("load", () => resolve(), { once: true });
        img.addEventListener(
          "error",
          () => {
            missing.push(img.getAttribute("src"));
            resolve();
          },
          { once: true }
        );
      })
  );
  return Promise.all(tasks).then(() => ({ loaded: imgs.length - missing.length, missing }));
}
