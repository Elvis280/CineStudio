"""Free-tier Gemini 3.8 Flash TTS with local Whisper word alignment."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import sqlite3  # read-only migration from the previous quota store
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from contextlib import contextmanager, closing
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from backend.audio.provider import AudioProvider, SynthesisResult, TTSProviderError
from backend.models.audio import TimingProvenance, VoiceConfig, WordTiming
from backend.models.narration import GEMINI_ACHIRD_VOICE

MODEL = "gemini-3.8-flash-tts"
VOICE = "Achird"
STYLE = "Friendly conversational technical teacher, clear Hinglish, measured pace, natural pauses."
CACHE_VERSION = "gemini-3.8-achird-whisper-v2"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
MAX_BATCH_WORDS = 230  # preserve whole scenes while fitting longer free-tier overviews
MAX_DAILY_REQUESTS = 10
MAX_MINUTE_REQUESTS = 3


def group_scenes(items, *, max_words=MAX_BATCH_WORDS):
    """Combine consecutive scenes, not independently billed requests per scene."""
    groups, batch, words = [], [], 0
    for item in items:
        n = len(item[1].split())
        if n == 0:
            raise TTSProviderError("Gemini narration contains an empty scene.", category="invalid_input")
        if batch and words + n > max_words:
            groups.append(batch)
            batch, words = [], 0
        batch.append(item)
        words += n
    if batch:
        groups.append(batch)
    return groups


def alignment_parts(texts, max_words=45):
    """Small reference chunks separated by explicit non-spoken pause tags."""
    parts = []
    for text in texts:
        words = text.split()
        while words:
            # Do not create a one-word trailing alignment window.
            if len(words) <= max_words + 6:
                parts.append(" ".join(words))
                break
            limit = min(max_words,len(words))
            if len(words)>max_words:
                stops = [i+1 for i,w in enumerate(words[:limit])
                         if i>=limit//2 and w.endswith((".", "?", "!", ";", "\u0964"))]
                if stops:
                    limit = stops[-1]
            parts.append(" ".join(words[:limit]))
            words = words[limit:]
    return parts


class SpeechQuota:
    """Durable rolling limits shared across jobs and backend restarts.

    This is quota accounting, not an evictable cache. A tiny JSON ledger
    keeps SQLite reserved for finished videos; a separate OS lock serializes
    reservations while atomic replacement keeps the ledger crash-safe.
    """
    def __init__(self, path: Path, *, legacy_path: Path | None = None):
        self.path = Path(path)
        self.legacy_path = legacy_path

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Lock a stable file, not the JSON file that is atomically replaced.
        with self.path.with_suffix(".lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _write(self, values: list[float]):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as f:
                temp = Path(f.name)
                json.dump(values, f, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            temp.replace(self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def _read(self) -> list[float]:
        if self.path.exists():
            values = json.loads(self.path.read_text(encoding="utf-8"))
        elif self.legacy_path is not None and self.legacy_path.exists():
            # Import existing reservations before retiring the old database.
            with closing(sqlite3.connect(
                self.legacy_path.resolve().as_uri() + "?mode=ro", uri=True
            )) as db:
                values = [row[0] for row in db.execute(
                    "SELECT called_at FROM gemini_speech_calls ORDER BY called_at"
                )]
        else:
            values = []
        if not isinstance(values, list) or any(
            isinstance(v, bool) or not isinstance(v, (float, int))
            or not math.isfinite(v) for v in values
        ):
            raise ValueError("Invalid speech quota ledger")
        return sorted(values)

    def _reserve(self, now: float) -> float:
        try:
            with self._locked():
                values = [v for v in self._read() if v > now - 86400]
                # Always persist migration even if this reservation is denied.
                if not self.path.exists():
                    self._write(values)
                if self.legacy_path is not None:
                    self.legacy_path.unlink(missing_ok=True)
                if len(values) >= MAX_DAILY_REQUESTS:
                    raise TTSProviderError(
                        "Gemini TTS free daily allowance exhausted. Resume later or choose an Edge voice.",
                        category="quota_exhausted")
                recent = [v for v in values if v > now - 60]
                if len(recent) >= MAX_MINUTE_REQUESTS:
                    return max(0.1, recent[0] + 60 - now + 0.1)
                self._write([*values, now])
                return 0.0
        except (OSError, ValueError, sqlite3.Error) as exc:
            # Never spend an untracked request because the ledger is broken.
            raise TTSProviderError(
                "Gemini TTS quota ledger is unavailable. No speech request was made.",
                category="quota_exhausted") from exc

    async def reserve(self):
        while True:
            delay = await asyncio.to_thread(self._reserve, time.time())
            if not delay:
                return
            await asyncio.sleep(delay)


def _decode_wav(payload: dict) -> bytes:
    chunks = []
    for step in payload.get("steps", []):
        if step.get("type") not in {"model_output", None}:
            continue
        for block in step.get("content", []):
            if block.get("type") == "audio" and block.get("data"):
                chunks.append(base64.b64decode(block["data"], validate=True))
    # Some API versions expose outputs directly.
    if not chunks:
        for block in payload.get("outputs", []):
            if block.get("type") == "audio" and block.get("data"):
                chunks.append(base64.b64decode(block["data"], validate=True))
    if len(chunks) != 1:
        raise TTSProviderError("Gemini returned no single complete WAV recording.", category="empty_audio")
    _wav_info(chunks[0])
    return chunks[0]


def _wav_info(data: bytes):
    try:
        with wave.open(io.BytesIO(data), "rb") as f:
            if f.getnchannels() != 1 or f.getsampwidth() != 2 or f.getframerate() != 24000:
                raise ValueError("Unexpected audio encoding")
            frames = f.readframes(f.getnframes())
            if not frames or len(frames) != f.getnframes()*2:
                raise ValueError("Empty or truncated audio")
            return frames, f.getframerate()
    except (wave.Error, EOFError, ValueError) as exc:
        raise TTSProviderError("Gemini returned invalid PCM WAV.", category="invalid_audio") from exc


def _wav_slice(frames: bytes, rate: int, start: float, end: float) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(frames[round(start*rate)*2:round(end*rate)*2])
    return out.getvalue()


def _token(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold()
                   if unicodedata.category(ch)[0] in {"L", "M", "N"})


def align_reference(source: str, observed: list[dict], duration: float) -> list[WordTiming]:
    """Map Whisper word timestamps onto the known verbatim narration.

    Exact matched words retain Whisper provenance. Non-matching words (often
    transliterated technical terms) receive estimated timestamps within nearby
    measured anchors, rather than falsely claiming precise alignment.
    """
    reference = source.split()
    recognized = []
    for row in observed:
        w = str(row.get("word", "")).strip()
        a, b = float(row["start"]), float(row["end"])
        if _token(w) and math.isfinite(a) and math.isfinite(b) and 0 <= a < b <= duration+0.25:
            recognized.append((w, max(0.0, a), min(duration, b)))
    if not reference or not recognized:
        raise TTSProviderError("Whisper could not identify narration words.", category="alignment_failed")
    matcher = SequenceMatcher(None, [_token(w) for w in reference],
                              [_token(w[0]) for w in recognized], autojunk=False)
    blocks = matcher.get_matching_blocks()
    matches = sum(b.size for b in blocks)
    if matches / len(reference) < 0.35 or not 0.45 <= len(recognized)/len(reference) <= 1.8:
        raise TTSProviderError(
            "Whisper transcript differs too much from the script; refusing inaccurate lip sync.",
            category="alignment_failed")
    output = []
    i = j = 0
    def add(word, a, b, provenance):
        a = max(0.0, min(duration, a))
        if output:
            a = max(a, output[-1].end_seconds)
        b = max(a, min(duration, b))
        output.append(WordTiming(word=word, start_seconds=a, end_seconds=b,
                                 duration_seconds=b-a, provenance=provenance))
    for block in blocks:
        gap = reference[i:block.a]
        if gap:
            a = recognized[j][1] if j < block.b else (
                output[-1].end_seconds if output else 0.0)
            b = recognized[block.b-1][2] if j < block.b else (
                recognized[block.b][1] if block.b < len(recognized) else duration)
            for k, word in enumerate(gap):
                add(word, a+(b-a)*k/len(gap), a+(b-a)*(k+1)/len(gap),
                    TimingProvenance.ESTIMATED_FALLBACK)
        for k in range(block.size):
            _, a, b = recognized[block.b+k]
            add(reference[block.a+k], a, b, TimingProvenance.WHISPER_ALIGNED)
        i, j = block.a+block.size, block.b+block.size
    return output


def split_aligned_batch(wav: bytes, texts: list[str], timing: list[WordTiming]) -> list[SynthesisResult]:
    frames, rate = _wav_info(wav)
    duration = len(frames)/(2*rate)
    if sum(len(t.split()) for t in texts) != len(timing):
        raise TTSProviderError("Alignment did not cover all scene words.", category="alignment_failed")
    result, cursor, start = [], 0, 0.0
    for index, text in enumerate(texts):
        count = len(text.split())
        words = timing[cursor:cursor+count]
        if not words or sum(w.provenance == TimingProvenance.WHISPER_ALIGNED for w in words)/count < 0.25:
            raise TTSProviderError("A Gemini scene has insufficient measured speech anchors.", category="alignment_failed")
        cursor += count
        end = duration if index == len(texts)-1 else (
            words[-1].end_seconds + timing[cursor].start_seconds)/2
        if end <= start:
            raise TTSProviderError("Invalid Gemini scene split.", category="alignment_failed")
        relative = []
        for w in words:
            a = max(0.0, min(end-start, w.start_seconds-start))
            b = max(a, min(end-start, w.end_seconds-start))
            relative.append(w.model_copy(update={"start_seconds":a,"end_seconds":b,"duration_seconds":b-a}))
        result.append(SynthesisResult(
            audio_bytes=_wav_slice(frames, rate, start, end),
            audio_format="wav", word_timings=relative,
            timing_provenance=TimingProvenance.WHISPER_ALIGNED,
            warnings=["Unmatched transcript words use estimated timings." ] if any(
                w.provenance == TimingProvenance.ESTIMATED_FALLBACK for w in relative) else [],
            metadata={"model": MODEL, "voice": VOICE, "alignment": "local_whisper"},
        ))
        start = end
    return result


class GeminiTTSProvider(AudioProvider):
    name = "gemini_tts"

    def __init__(self, settings, *, cache_dir: Path | None = None, transport=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir or settings.audio_cache_dir)
        self.transport = transport

    def _check_config(self, cfg: VoiceConfig):
        if cfg.voice != GEMINI_ACHIRD_VOICE:
            raise TTSProviderError("Only the approved Gemini Achird voice is supported.", category="invalid_input")
        if not self.settings.gemini_tts_free_tier or not self.settings.gemini_api_key:
            raise TTSProviderError(
                "Gemini TTS requires GEMINI_TTS_FREE_TIER=true and a confirmed unbilled Gemini API key.",
                category="missing_configuration")

    async def _request_wav(self, text: str, timeout_seconds: float) -> bytes:
        key = self.settings.gemini_api_key
        quota = SpeechQuota(
            Path(self.settings.database_path).with_name("gemini_tts_quota.json"),
            legacy_path=Path(self.settings.database_path).with_name("gemini_tts_quota.sqlite3"),
        )
        await quota.reserve()
        payload = {
            "model": MODEL,
            "input": [{"type": "user_input", "content": [{"type":"text", "text": text,
                      "annotations":[{"type":"speech_metadata","style":STYLE}]}]}],
            "response_format": {"type":"audio","mime_type":"audio/wav","sample_rate":24000},
            "generation_config": {"speech_config":[{"voice":VOICE}]},
            "store": False,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds, transport=self.transport) as client:
                response = await client.post(ENDPOINT, headers={"x-goog-api-key":key}, json=payload)
            if response.status_code == 429:
                raise TTSProviderError("Gemini free quota reached. Resume later or select an Edge voice.", category="quota_exhausted")
            if response.status_code != 200:
                raise TTSProviderError(f"Gemini TTS rejected the request (HTTP {response.status_code}). No paid fallback was attempted.",
                                       category="authentication" if response.status_code in {401, 403} else "provider_error")
            return _decode_wav(response.json())
        except httpx.RequestError as exc:
            raise TTSProviderError("Gemini TTS connection failed. No automatic paid or duplicate retry.", category="network_error") from exc
        except (ValueError, TypeError) as exc:
            raise TTSProviderError("Gemini audio response was not valid.", category="invalid_audio") from exc

    def _transcribe(self, wav_path: Path, text: str, parts=None):
        python = self.settings.gemini_tts_whisper_python or sys.executable
        worker = Path(__file__).with_name("whisper_worker.py")
        with tempfile.TemporaryDirectory(prefix="reposketch_alignment_") as tmp:
            inp, out = Path(tmp)/"input.json", Path(tmp)/"words.json"
            inp.write_text(json.dumps({"audio":str(wav_path.resolve()),"transcript":text,"parts":parts,"model_path":self.settings.gemini_tts_whisper_model},ensure_ascii=False),encoding="utf8")
            run = subprocess.run([python,str(worker),str(inp),str(out)],capture_output=True,timeout=600)
            if run.returncode != 0 or not out.exists():
                raise TTSProviderError(
                    "Local Whisper alignment failed. Check GEMINI_TTS_WHISPER_PYTHON and the multilingual base model.",
                    category="alignment_failed")
            return json.loads(out.read_text(encoding="utf8"))

    async def synthesize_batch(self, texts: list[str], cfg: VoiceConfig, *, timeout_seconds=180.0):
        self._check_config(cfg)
        if self.transport is None:
            path = Path(self.settings.gemini_tts_whisper_model) if self.settings.gemini_tts_whisper_model else Path.home()/".cache"/"whisper"/"base.pt"
            if not path.is_file():
                raise TTSProviderError("Local multilingual Whisper base model is missing; no Gemini request was made.", category="missing_configuration")
        if not texts or any(not t.strip() for t in texts):
            raise TTSProviderError("Cannot synthesize empty Gemini narration.", category="invalid_input")
        text = "\n\n".join(texts)
        parts = alignment_parts(texts)
        delivery = " <long pause> ".join(parts)
        digest = hashlib.sha256(json.dumps([CACHE_VERSION, STYLE, texts], ensure_ascii=False).encode()).hexdigest()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        wav_path = self.cache_dir / f"gemini_{digest}.wav"
        wav = None
        if wav_path.is_file():
            try:
                cached = wav_path.read_bytes()
                _wav_info(cached)
                wav = cached
            except (FileNotFoundError, TTSProviderError):
                # A damaged WAV is not a valid checkpoint; the same free quota guard applies to retry.
                pass
        if wav is None:
            wav = await self._request_wav(delivery, max(120.0, timeout_seconds))
            temp = wav_path.with_suffix(".tmp")
            temp.write_bytes(wav)
            temp.replace(wav_path)
        frames, rate = _wav_info(wav)
        duration = len(frames)/(2*rate)
        observed = await asyncio.to_thread(self._transcribe, wav_path, text, parts)
        aligned = align_reference(text, observed, duration)
        return split_aligned_batch(wav, texts, aligned)

    async def synthesize(self, text, voice_config, *, timeout_seconds=180.0):
        return (await self.synthesize_batch([text], voice_config, timeout_seconds=timeout_seconds))[0]
