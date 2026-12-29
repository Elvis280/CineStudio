"""Bridge invoking the existing Node.js CompositionBuilder & HyperFrames CLI safely."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable


def build_composition_with_node(
    *,
    payload_path: Path,
    comp_dir: Path,
    manifest_out_path: Path,
) -> dict:
    """Invoke renderer/src/engine/CompositionBuilder.js to build HTML with zero manual authoring."""
    comp_dir.mkdir(parents=True, exist_ok=True)
    # Copy local bundled assets into the composition dir to keep HyperFrames lint clean (zero ../)
    shutil.copy2("renderer/vendor/gsap.min.js", comp_dir / "gsap.min.js")
    for sub in ("doodles", "technology"):
        dst = comp_dir / "assets" / sub
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(Path("renderer/assets") / sub, dst)

    js_driver = f"""
import fs from 'node:fs';
import path from 'node:path';
import {{ DoodleRegistry }} from './renderer/src/assets/DoodleRegistry.js';
import {{ TechnologyLogoRegistry }} from './renderer/src/assets/TechnologyLogoRegistry.js';
import {{ buildCompositionHtml }} from './renderer/src/engine/CompositionBuilder.js';

const payload = JSON.parse(fs.readFileSync({json.dumps(str(payload_path.resolve()))}, 'utf8'));
const doodleManifest = JSON.parse(fs.readFileSync('renderer/assets/doodles/registry.json', 'utf8'));
const techManifest = JSON.parse(fs.readFileSync('renderer/assets/technology/registry.json', 'utf8'));
const css = fs.readFileSync('renderer/src/design/designTokens.css', 'utf8');

const {{ html, manifest }} = buildCompositionHtml({{
  compositionId: payload.composition_id,
  title: payload.title,
  brandLabel: payload.brand_label,
  characterStyle: payload.character_style || 'stickman',
  designTokensCss: css,
  totalDurationSeconds: payload.total_duration_seconds,
  audioSrc: payload.audio_src || null,
  audioStartSeconds: payload.audio_start_seconds || 0,
  audioDurationSeconds: payload.audio_duration_seconds || 0,
  doodleRegistry: new DoodleRegistry(doodleManifest),
  techRegistry: new TechnologyLogoRegistry(techManifest),
  architectureArtifact: payload.architecture_artifact || null,
  scenes: payload.scenes || [],
}});

fs.writeFileSync({json.dumps(str((comp_dir / "index.html").resolve()))}, html, 'utf8');
fs.writeFileSync({json.dumps(str(manifest_out_path.resolve()))}, JSON.stringify(manifest, null, 2), 'utf8');
console.log(JSON.stringify({{ ok: true, scenes: manifest.scene_count, duration: manifest.total_duration_seconds }}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_driver],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"CompositionBuilder failed (exit {proc.returncode}): {proc.stderr[-800:]}")
    return json.loads(manifest_out_path.read_text(encoding="utf-8"))


def render_with_hyperframes(
    *,
    comp_dir: Path,
    output_mp4: Path,
    timeout_seconds: float = 2400.0,
    is_cancelled: Callable[[], bool] | None = None,
) -> float:
    """Render a HyperFrames composition directory to MP4 with safe subprocess cancellation."""
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    # Build composition relative to renderer/ if inside renderer/, else pass comp_dir directly as project root
    log_path = comp_dir / "render.log"
    t0 = time.monotonic()
    cmd = [
        "npx.cmd", "--yes", "hyperframes@0.10.80", "render",
        str(comp_dir.resolve()),
        "-c", "index.html",
        "-o", str(output_mp4.resolve()),
    ]
    # Write output to a log file (NOT subprocess.PIPE) to prevent OS pipe-buffer deadlocks on long renders!
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_f:
        proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=subprocess.STDOUT,
        )
        try:
            while proc.poll() is None:
                if is_cancelled and is_cancelled():
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise RuntimeError("Rendering cancelled by user.")
                if time.monotonic() - t0 > timeout_seconds:
                    proc.terminate()
                    raise TimeoutError(f"HyperFrames render exceeded {timeout_seconds}s timeout.")
                time.sleep(0.5)
        finally:
            if proc.poll() is None:
                proc.kill()
    if proc.returncode != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:] if log_path.exists() else ""
        raise RuntimeError(f"HyperFrames render failed (exit {proc.returncode}): {tail}")
    return round(time.monotonic() - t0, 2)
