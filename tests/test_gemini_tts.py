"""Focused regressions for the free Gemini narrator and local scene alignment."""
import base64
import io
import json
import sqlite3
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest

from backend.audio.gemini_tts_provider import (
    GeminiTTSProvider, SpeechQuota, group_scenes, alignment_parts, align_reference,
    _wav_info, split_aligned_batch, MAX_DAILY_REQUESTS, MODEL,
)
from backend.audio.provider import TTSProviderError
from backend.models.audio import VoiceConfig, TimingProvenance
from backend.models.narration import GEMINI_ACHIRD_VOICE, narration_options, resolve_voice
from tests.test_video_orchestration import _settings

def _wav(seconds):
    out=io.BytesIO()
    with wave.open(out,"wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(b"\0\0"*int(24000*seconds))
    return out.getvalue()

def test_options_and_quota_limits(tmp_path):
    assert GEMINI_ACHIRD_VOICE not in [v["id"] for v in narration_options()["languages"][1]["voices"]]
    hinge=narration_options(gemini_available=True)["languages"][1]
    assert hinge["default_voice"] == GEMINI_ACHIRD_VOICE
    assert resolve_voice("hinglish",GEMINI_ACHIRD_VOICE)==GEMINI_ACHIRD_VOICE
    with pytest.raises(ValueError):
        resolve_voice("hinglish","gemini-Unknown")
    with pytest.raises(ValueError):
        resolve_voice("english",GEMINI_ACHIRD_VOICE)
    quota=SpeechQuota(tmp_path/"quota.json")
    assert quota._reserve(100000)==0
    assert quota._reserve(100001)==0
    assert quota._reserve(100002)==0
    assert quota._reserve(100003)>0
    for i in range(MAX_DAILY_REQUESTS-3):
        assert quota._reserve(100100+i*61)==0
    with pytest.raises(TTSProviderError, match="daily allowance"):
        SpeechQuota(tmp_path/"quota.json")._reserve(101000)

def test_quota_restart_migration_and_corruption(tmp_path):
    old = tmp_path / "gemini_tts_quota.sqlite3"
    ledger = tmp_path / "gemini_tts_quota.json"
    with sqlite3.connect(old) as db:
        db.execute("CREATE TABLE gemini_speech_calls (called_at REAL NOT NULL)")
        db.executemany("INSERT INTO gemini_speech_calls VALUES (?)",
                       [(100000,), (100001,), (100002,)])
    db.close()
    # Import prior reservations and deny rather than lose the minute cap.
    assert SpeechQuota(ledger, legacy_path=old)._reserve(100003) > 0
    assert not old.exists()
    assert json.loads(ledger.read_text()) == [100000, 100001, 100002]
    # Re-open the ledger exactly as a fresh backend would.
    assert SpeechQuota(ledger, legacy_path=old)._reserve(100004) > 0
    assert SpeechQuota(ledger)._reserve(100063) == 0
    ledger.write_text("damaged")
    with pytest.raises(TTSProviderError, match="ledger is unavailable"):
        SpeechQuota(ledger)._reserve(100064)


def test_concurrent_quota_reservations(tmp_path):
    ledger=tmp_path / "quota.json"
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda _: SpeechQuota(ledger)._reserve(100000), range(8)))
    assert results.count(0) == 3
    assert all(v > 0 for v in results if v != 0)
    assert json.loads(ledger.read_text()) == [100000] * 3


@pytest.mark.asyncio
async def test_free_gemini_batch_cache_alignment_and_fail_closed(tmp_path,monkeypatch):
    settings=replace(_settings(tmp_path),gemini_api_key="fake-free-key",gemini_tts_free_tier=True,
                     audio_cache_dir=tmp_path/"cache")
    calls=[]
    def handle(request):
        assert request.url.host=="generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"]=="fake-free-key"
        data=__import__("json").loads(request.content)
        assert data["model"]==MODEL and data["generation_config"]["speech_config"]==[{"voice":"Achird"}]
        assert "<long pause>" in data["input"][0]["content"][0]["text"]
        assert data["store"] is False
        calls.append(data)
        return httpx.Response(200,json={"steps":[{"type":"model_output","content":[
            {"type":"audio","data":base64.b64encode(_wav(4)).decode()}]}]})
    provider=GeminiTTSProvider(settings,transport=httpx.MockTransport(handle))
    monkeypatch.setattr(provider,"_transcribe",lambda *args:[
        {"word":w,"start":i*.5,"end":i*.5+.4} for i,w in enumerate("alpha beta gamma delta epsilon zeta".split())])
    cfg=VoiceConfig(provider="gemini_tts",voice=GEMINI_ACHIRD_VOICE)
    texts=["alpha beta gamma","delta epsilon zeta"]
    first=await provider.synthesize_batch(texts,cfg)
    second=await provider.synthesize_batch(texts,cfg)
    assert len(calls)==1
    assert len(first)==len(second)==2 and all(r.audio_format=="wav" for r in first)
    assert [w.word for r in first for w in r.word_timings]==(" ".join(texts)).split()
    assert all(w.provenance==TimingProvenance.WHISPER_ALIGNED for r in first for w in r.word_timings)
    seconds=sum(len(_wav_info(r.audio_bytes)[0])/48000 for r in first)
    assert seconds==pytest.approx(4,abs=.001)
    assert all(r.word_timings[0].start_seconds>=0 for r in first)
    disabled=GeminiTTSProvider(replace(settings,gemini_tts_free_tier=False),transport=httpx.MockTransport(handle))
    with pytest.raises(TTSProviderError,match="confirmed unbilled"):
        await disabled.synthesize_batch(texts,cfg)
    assert len(calls)==1
    with pytest.raises(TTSProviderError,match="differs too much"):
        align_reference("one two three",[{"word":"unrelated","start":0,"end":1}],2)

def test_batch_size_and_estimated_words():
    items=[(str(i),"word "*45) for i in range(12)]
    assert len(group_scenes(items))==3
    assert sum(len(x) for x in group_scenes(items))==12
    long_overview=[(str(i),"word "*n) for i,n in enumerate([78,110,37,89,134,125,58,50,81,61,80,94,55])]
    batches=group_scenes(long_overview)
    assert len(batches)==5
    assert [item for batch in batches for item in batch]==long_overview
    assert all(sum(len(t.split()) for _,t in batch)<=230 for batch in batches)
    assert all(6 < len(t.split())<=51 for t in alignment_parts(["word "*95]))
    aligned=align_reference("one two three four",[{"word":"one","start":0,"end":.4},
        {"word":"three","start":1,"end":1.4},{"word":"four","start":1.5,"end":1.9}],2)
    assert aligned[1].provenance==TimingProvenance.ESTIMATED_FALLBACK
    assert aligned[1].start_seconds>=aligned[0].end_seconds
    assert len(split_aligned_batch(_wav(2),["one two","three four"],aligned))==2
