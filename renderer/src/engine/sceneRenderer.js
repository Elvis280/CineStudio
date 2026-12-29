/**
 * Scene renderer helpers for the RepoSketch warm-paper / dot-grid visual style.
 */

import { THEME } from "../character/characterConfig.js";

export function applyPaperTheme(stageEl) {
  if (!stageEl) return;
  stageEl.style.backgroundColor = THEME.paper;
  stageEl.style.backgroundImage = `radial-gradient(${THEME.dot} 1.25px, transparent 1.25px)`;
  stageEl.style.backgroundSize = "28px 28px";
  stageEl.style.color = THEME.ink;
}
