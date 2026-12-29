"""Configurable pronunciation preprocessing that preserves original narration mappings."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from backend.models.audio import PronunciationMapping

DEFAULT_PRONUNCIATION_DICT: dict[str, str] = {
    "API": "A P I",
    "APIs": "A P I's",
    "SQL": "sequel",
    "HTTP": "H T T P",
    "HTTPS": "H T T P S",
    "JSON": "jay-sawn",
    "GitHub": "Git-Hub",
    "WSGI": "whiskey",
    "ASGI": "ass-gee",
    "PostgreSQL": "Post-gres Q L",
    "NumPy": "Num-Pie",
    "PyTorch": "Pie-Torch",
    "CLI": "C L I",
    "URL": "U R L",
    "URLs": "U R L's",
    "SHA": "shah",
    "TTS": "T T S",
    "SVG": "S V G",
    "GSAP": "G-sap",
    "MP4": "M P 4",
}


@dataclass(frozen=True)
class NormalizedNarration:
    """Result of preprocessing narration for TTS while keeping original phrases mapped."""

    original_text: str
    spoken_text: str
    mappings: list[PronunciationMapping]
    dictionary_version: str


class PronunciationNormalizer:
    """Rewrites technical acronyms/names for clearer TTS while tracking exact span mappings."""

    def __init__(self, dictionary: dict[str, str] | None = None) -> None:
        self.dictionary = dict(DEFAULT_PRONUNCIATION_DICT if dictionary is None else dictionary)
        # Sort longest keys first so "HTTPS" matches before "HTTP", "APIs" before "API", etc.
        self._sorted_keys = sorted(self.dictionary.keys(), key=len, reverse=True)
        if self._sorted_keys:
            escaped = [re.escape(k) for k in self._sorted_keys]
            self._pattern = re.compile(r"\b(" + "|".join(escaped) + r")\b")
        else:
            self._pattern = None
        self._lookup_exact = {k: v for k, v in self.dictionary.items()}

    @property
    def version(self) -> str:
        payload = json.dumps(self.dictionary, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    def normalize(self, text: str) -> NormalizedNarration:
        if not text or not self._pattern:
            return NormalizedNarration(
                original_text=text,
                spoken_text=text,
                mappings=[],
                dictionary_version=self.version,
            )

        out_parts: list[str] = []
        mappings: list[PronunciationMapping] = []
        cursor = 0
        spoken_cursor = 0

        for match in self._pattern.finditer(text):
            orig_start, orig_end = match.span()
            orig_term = match.group(0)
            spoken_term = self._lookup_exact.get(orig_term, orig_term)

            prefix = text[cursor:orig_start]
            out_parts.append(prefix)
            spoken_cursor += len(prefix)

            spoken_start = spoken_cursor
            out_parts.append(spoken_term)
            spoken_cursor += len(spoken_term)

            mappings.append(
                PronunciationMapping(
                    original_term=orig_term,
                    spoken_term=spoken_term,
                    original_start=orig_start,
                    original_end=orig_end,
                    spoken_start=spoken_start,
                    spoken_end=spoken_cursor,
                )
            )
            cursor = orig_end

        tail = text[cursor:]
        out_parts.append(tail)

        return NormalizedNarration(
            original_text=text,
            spoken_text="".join(out_parts),
            mappings=mappings,
            dictionary_version=self.version,
        )
