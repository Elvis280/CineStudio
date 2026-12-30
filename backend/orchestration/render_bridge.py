"""Bridge invoking the existing Node.js CompositionBuilder & HyperFrames CLI safely."""

from __future__ import annotations

import json
import math
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Callable

from backend.models.video_job import RenderProgress


def build_composition_with_node(
    *,
    payload_path: Path,
    comp_dir: Path,
    manifest_out_path: Path,
) -> dict:
    """Invoke renderer/src/engine/CompositionBuilder.js to build HTML with zero manual authoring."""
    driver=(Path(__file__).resolve().parents[2]/"renderer"/"src"/"cli"/"compose.mjs")
    proc=subprocess.run(
        ["node",str(driver),str(payload_path.resolve()),str(comp_dir.resolve()),str(manifest_out_path.resolve())],
        capture_output=True,text=True,check=False,timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"CompositionBuilder failed (exit {proc.returncode}): {proc.stderr[-800:]}")
    return json.loads(manifest_out_path.read_text(encoding="utf-8"))


def _stop_render_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        # npx.cmd creates a descendant Node/browser process tree. Stopping only
        # the wrapper leaves orphaned Chromium workers and ongoing renders.
        subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True, check=False, timeout=15)
    if proc.poll() is None:
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        else:
            proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()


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
    installed = os.getenv("REPOSKETCH_HYPERFRAMES_BIN", "").strip()
    if installed and not Path(installed).is_file():
        raise RuntimeError("Configured HyperFrames binary is unavailable.")
    launch = [installed] if installed else [
        (shutil.which("npx.cmd") or shutil.which("npx") or "npx"), "--yes", "hyperframes@0.10.80"]
    cmd = [
        *launch, "render",
        str(comp_dir.resolve()),
        "-c", "index.html",
        "-o", str(output_mp4.resolve()),
    ]
    # Chromium GPU capture can terminate natively on Windows. Use a bounded
    # software capture process there, retaining the default on other hosts.
    if os.name == "nt" or os.getenv("REPOSKETCH_RENDER_SOFTWARE", "").lower() in {"1", "true", "yes"}:
        cmd.extend(["--workers", "2", "--no-browser-gpu", "--quality", "looks"])
    # Write output to a log file (NOT subprocess.PIPE) to prevent OS pipe-buffer deadlocks on long renders!
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_f:
        proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        try:
            while proc.poll() is None:
                if is_cancelled and is_cancelled():
                    _stop_render_process(proc)
                    raise RuntimeError("Rendering cancelled by user.")
                if time.monotonic() - t0 > timeout_seconds:
                    _stop_render_process(proc)
                    raise TimeoutError(f"HyperFrames render exceeded {timeout_seconds}s timeout.")
                time.sleep(0.5)
        finally:
            if proc.poll() is None:
                _stop_render_process(proc)
    if proc.returncode != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:] if log_path.exists() else ""
        raise RuntimeError(f"HyperFrames render failed (exit {proc.returncode}): {tail}")
    return round(time.monotonic() - t0, 2)


_RENDER_PHASES = {
    "compile": "Preparing composition",
    "extract_video": "Preparing media",
    "process_audio": "Preparing audio",
    "start_browsers": "Starting capture workers",
    "capture": "Capturing frames",
    "encode": "Encoding video",
    "assemble": "Assembling MP4",
}


def read_render_progress(log_path: Path, elapsed_seconds: float | None = None) -> RenderProgress | None:
    """Read the last valid structured status from a bounded log tail; never expose raw logs."""
    try:
        with log_path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            stream.seek(max(0, stream.tell() - 65536))
            tail = stream.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        if "@hf-progress " not in line:
            continue
        try:
            event = json.loads(line.split("@hf-progress ", 1)[1])
            code = event["code"]
            percent = float(event["pct"])
            if code not in _RENDER_PHASES or not math.isfinite(percent) or not 0 <= percent <= 100:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        progress = RenderProgress(phase=_RENDER_PHASES[code], percent=percent)
        if code in {"capture", "encode"}:
            done, total = event.get("done"), event.get("total")
            if type(done) is int and type(total) is int and 0 <= done <= total and total > 0:
                progress.frames_done, progress.frames_total = done, total
                # Capture ETA is a rough average measured from stage start,
                # not a promise about encoding, assembly, or overall completion.
                if code == "capture" and done >= 30 and elapsed_seconds and elapsed_seconds >= 5:
                    progress.estimated_capture_seconds_remaining = max(0, round((total - done) * elapsed_seconds / done))
        return progress
    return None
