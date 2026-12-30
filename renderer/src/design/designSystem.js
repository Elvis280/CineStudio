/**
 * RepoSketch Shared Visual Design System (Milestone 6)
 * Single source of truth for palette, typography, safe zones, and animation timings.
 */

export const DESIGN_TOKENS = Object.freeze({
  canvas: {
    width: 1920,
    height: 1080,
    aspectRatio: '16:9',
  },
  colors: {
    paper: '#faf7ed',
    surface: '#fffdf5',
    surfaceMuted: '#f3efe2',
    ink: '#1e2022',
    inkMuted: '#5b616a',
    teal: '#1a535c',
    tealSoft: '#e3f1f2',
    amber: '#f59e0b',
    amberDark: '#b45309',
    amberSoft: '#fef3c7',
    success: '#15803d',
    successSoft: '#dcfce7',
    danger: '#b91c1c',
    dangerSoft: '#fee2e2',
    dotGrid: '#d3cec2',
  },
  typography: {
    headingFont: "'Nunito', 'Poppins', 'Segoe UI', system-ui, sans-serif",
    bodyFont: "'Nunito', 'Segoe UI', system-ui, sans-serif",
    monoFont: "'JetBrains Mono', 'Cascadia Code', 'Consolas', monospace",
    sizes: {
      headline: 54,
      subhead: 28,
      cardTitle: 32,
      body: 22,
      caption: 32,
      tag: 17,
      code: 24,
    },
  },
  safeZones: {
    marginX: 64,
    marginTop: 48,
    marginBottom: 40,
    // Reserved left area when VIsEl mascot is visible
    mascot: { x: 40, y: 240, width: 470, height: 780 },
    // Reserved bottom area for phrase-level captions
    caption: { x: 520, y: 928, width: 1320, height: 108 },
    // Primary content area beside mascot and above captions
    contentWithMascot: { x: 540, y: 190, width: 1316, height: 710 },
    // Full-width content area when mascot exits for dense diagrams/code
    contentFullWidth: { x: 64, y: 176, width: 1792, height: 732 },
    // Dedicated diagram safe box
    diagram: { x: 80, y: 200, width: 1760, height: 690 },
  },
  timing: {
    enterDuration: 0.55,
    exitDuration: 0.4,
    cardRevealDuration: 0.45,
    cardStagger: 0.14,
    highlightDuration: 0.35,
    cameraPanDuration: 0.85,
    sceneTransitionDuration: 0.35,
    easeOut: 'power2.out',
    easeInOut: 'power2.inOut',
    easePop: 'back.out(1.45)',
  },
  borders: {
    cardWidth: 5,
    pillWidth: 4,
    radiusHandDrawn: '24px 18px 26px 20px',
    shadowOffset: '7px 7px 0 rgba(30, 32, 34, 0.12)',
  },
});

/**
 * Compute layout box depending on whether the mascot is occupying the frame.
 * @param {boolean} mascotVisible
 */
export function getContentSafeZone(mascotVisible = true) {
  return mascotVisible
    ? DESIGN_TOKENS.safeZones.contentWithMascot
    : DESIGN_TOKENS.safeZones.contentFullWidth;
}
