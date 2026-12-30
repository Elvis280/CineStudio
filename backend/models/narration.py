"""Shared narration language and voice contract."""
from typing import Literal
import re

NarrationLanguage = Literal["english", "hinglish"]
DEFAULT_ENGLISH_VOICE = "en-AU-WilliamMultilingualNeural"
DEFAULT_HINGLISH_VOICE = "hi-IN-MadhurNeural"
GEMINI_ACHIRD_VOICE = "gemini-Achird"
VOICE_OPTIONS = {
    "english": [
        (DEFAULT_ENGLISH_VOICE, "William (Australia)"),
        ("en-US-ChristopherNeural", "Christopher (US)"),
        ("en-US-GuyNeural", "Guy (US)"),
        ("en-US-EricNeural", "Eric (US)"),
        ("en-IN-PrabhatNeural", "Prabhat (India)"),
    ],
    "hinglish": [
        (DEFAULT_HINGLISH_VOICE, "Madhur (India)"),
        ("hi-IN-SwaraNeural", "Swara (India)"),
        (DEFAULT_ENGLISH_VOICE, "William (Multilingual)"),
    ],
}

def default_voice(language: NarrationLanguage) -> str:
    return DEFAULT_HINGLISH_VOICE if language == "hinglish" else DEFAULT_ENGLISH_VOICE

def narration_rate(language: NarrationLanguage) -> str:
    # A mild pacing adjustment for conversational Hindi while retaining
    # measured word-boundary and duration checks.
    return "+10%" if language=="hinglish" else "+0%"


def resolve_voice(language: NarrationLanguage, voice: str | None = None) -> str:
    value = voice or default_voice(language)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise ValueError("Invalid narration voice identifier.")
    if value.startswith("gemini-"):
        if value != GEMINI_ACHIRD_VOICE or language != "hinglish":
            raise ValueError("Gemini Achird is available for Hinglish narration only.")
        return value
    if language == "hinglish" and not (value.startswith("hi-IN-") or "MultilingualNeural" in value):
        raise ValueError("Choose a Hindi or multilingual voice for Hinglish narration.")
    return value

def narration_options(*, gemini_available: bool = False) -> dict:
    languages = []
    for lang, options in VOICE_OPTIONS.items():
        voices = list(options)
        default = default_voice(lang)
        if gemini_available and lang == "hinglish":
            voices.insert(0, (GEMINI_ACHIRD_VOICE, "Achird (Gemini Flash TTS - free quota)"))
            default = GEMINI_ACHIRD_VOICE
        languages.append({"id": lang, "label": "Hinglish (Hindi + English)" if lang == "hinglish" else "English",
                          "default_voice": default, "voices": [{"id": v, "label": label} for v, label in voices]})
    return {"languages": languages}
