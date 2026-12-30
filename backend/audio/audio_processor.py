"""FFprobe audio inspection and safe cache file path helpers."""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_filename_segment(value: str, *, fallback: str = "item") -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", value.strip()).strip("._-")
    return cleaned[:80] or fallback


def safe_audio_path(base_dir: Path, cache_key: str, extension: str = "mp3") -> Path:
    """Build a safe, deterministic file path confined to base_dir."""
    root = base_dir.resolve()
    ext = sanitize_filename_segment(extension.lstrip("."), fallback="mp3")
    key = sanitize_filename_segment(cache_key, fallback="audio")
    target = (root / f"{key}.{ext}").resolve()
    if root not in target.parents:
        raise ValueError("Resolved audio path escapes cache directory.")
    return target


def probe_audio_duration(audio_path: Path, *, timeout_seconds: float = 15.0) -> float:
    """Measure actual audio duration in seconds using FFprobe."""
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_seconds, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({res.returncode}): {res.stderr.strip()}")

    data = json.loads(res.stdout or "{}")
    raw_duration = (data.get("format") or {}).get("duration")
    if raw_duration is None:
        raise RuntimeError(f"ffprobe did not report duration for {audio_path}")
    duration = float(raw_duration)
    if not math.isfinite(duration) or duration <= 0.0:
        raise RuntimeError(f"Measured audio duration is non-positive ({duration}) for {audio_path}")
    return round(duration, 4)


def probe_media_streams(media_path: Path, *, timeout_seconds: float = 15.0) -> dict:
    """Return stream metadata (video/audio presence, dimensions, fps, duration) via FFprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_seconds, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({res.returncode}): {res.stderr.strip()}")
    return json.loads(res.stdout or "{}")
