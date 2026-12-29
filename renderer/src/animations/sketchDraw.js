/**
 * Deterministic procedural sketch drawing utilities (Milestone 6).
 * Generates hand-drawn SVG shapes (boxes, arrows, circles, underlines, highlights)
 * using a seeded PRNG so renders are 100% reproducible across seeks and workers.
 */

function createSeededRandom(seed = 1337) {
  let state = (seed >>> 0) || 1;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function jitter(rng, amount) {
  return (rng() - 0.5) * 2 * amount;
}

/**
 * Hand-drawn rounded rectangle SVG path.
 */
export function sketchRectPath(x, y, w, h, { wobble = 2.6, seed = 42 } = {}) {
  const rng = createSeededRandom(seed);
  const r = (n) => Number(n.toFixed(1));
  const j = () => jitter(rng, wobble);
  return [
    `M ${r(x + j())} ${r(y + j())}`,
    `Q ${r(x + w * 0.5 + j())} ${r(y + j())} ${r(x + w + j())} ${r(y + j())}`,
    `Q ${r(x + w + j())} ${r(y + h * 0.5 + j())} ${r(x + w + j())} ${r(y + h + j())}`,
    `Q ${r(x + w * 0.5 + j())} ${r(y + h + j())} ${r(x + j())} ${r(y + h + j())}`,
    `Q ${r(x + j())} ${r(y + h * 0.5 + j())} ${r(x + j())} ${r(y + j())} Z`,
  ].join(' ');
}

/**
 * Hand-drawn ellipse/circle highlight SVG path.
 */
export function sketchEllipsePath(cx, cy, rx, ry, { wobble = 3.2, seed = 99 } = {}) {
  const rng = createSeededRandom(seed);
  const pts = [];
  const steps = 16;
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * Math.PI * 2;
    const px = cx + Math.cos(a) * rx + jitter(rng, wobble);
    const py = cy + Math.sin(a) * ry + jitter(rng, wobble);
    pts.push(`${Number(px.toFixed(1))} ${Number(py.toFixed(1))}`);
  }
  return `M ${pts[0]} L ${pts.slice(1).join(' L ')}`;
}

/**
 * Hand-drawn underline SVG path.
 */
export function sketchUnderlinePath(x, y, width, { wave = 4.5, seed = 7 } = {}) {
  const rng = createSeededRandom(seed);
  const r = (n) => Number(n.toFixed(1));
  const mid1 = x + width * 0.33;
  const mid2 = x + width * 0.66;
  return `M ${r(x)} ${r(y + jitter(rng, 2))} C ${r(mid1)} ${r(y - wave + jitter(rng, 2))}, ${r(mid2)} ${r(y + wave + jitter(rng, 2))}, ${r(x + width)} ${r(y + jitter(rng, 2))}`;
}

/**
 * Hand-drawn curved arrow SVG path + arrowhead polygon points.
 */
export function sketchArrow(x1, y1, x2, y2, { curve = -36, headSize = 16, seed = 21 } = {}) {
  const rng = createSeededRandom(seed);
  const mx = (x1 + x2) / 2 + jitter(rng, 6);
  const my = (y1 + y2) / 2 + curve + jitter(rng, 6);
  const r = (n) => Number(n.toFixed(1));
  const d = `M ${r(x1)} ${r(y1)} Q ${r(mx)} ${r(my)} ${r(x2)} ${r(y2)}`;
  const angle = Math.atan2(y2 - my, x2 - mx);
  const a1 = angle + Math.PI * 0.82;
  const a2 = angle - Math.PI * 0.82;
  const head = [
    `M ${r(x2 + Math.cos(a1) * headSize)} ${r(y2 + Math.sin(a1) * headSize)}`,
    `L ${r(x2)} ${r(y2)}`,
    `L ${r(x2 + Math.cos(a2) * headSize)} ${r(y2 + Math.sin(a2) * headSize)}`,
  ].join(' ');
  return { d, head };
}
