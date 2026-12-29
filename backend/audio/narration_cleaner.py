"""Viewer-facing narration sanitation and safe word-boundary summary truncation (Milestone 10)."""

from __future__ import annotations

import re

# Matches [ev:doc:readme], [ev:src:app:wsgi_app, ev:arch:gitdiagram], (ev:...), or bare ev:... tokens
_BRACKET_EV_RE = re.compile(r"\s*[\[(]\s*(?:ev:[A-Za-z0-9_.:-]+(?:\s*,\s*)?)+\s*[\])]")
_BARE_EV_RE = re.compile(r"\b(?:via|in|from|per|at)\s+ev:[A-Za-z0-9_.:-]+\b|\bev:[A-Za-z0-9_.:-]+\b", re.I)
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.;:!?])")


def strip_inline_evidence_markers(text: str) -> str:
    """Remove internal evidence identifiers from spoken narration and captions cleanly."""
    if not text:
        return ""
    out = _BRACKET_EV_RE.sub("", text)
    out = _BARE_EV_RE.sub("", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _MULTI_SPACE_RE.sub(" ", out)
    # Fix leftover empty phrasing like "as noted in ." -> "."
    out = re.sub(r"\bas noted in\s*([.,;!?])", r"\1", out, flags=re.I)
    out = re.sub(r"\bdefined in\s*([.,;!?])", r"\1", out, flags=re.I)
    out = re.sub(r"\bvia\s*([.,;!?])", r"\1", out, flags=re.I)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    out = _MULTI_SPACE_RE.sub(" ", out)
    return out.strip()


def truncate_summary_safely(text: str, max_chars: int = 220) -> str:
    """Truncate visual card summary at a sentence or word boundary — never mid-word."""
    cleaned = strip_inline_evidence_markers(text or "")
    if len(cleaned) <= max_chars:
        return cleaned

    slice_ = cleaned[:max_chars]
    # Prefer ending at the last complete sentence inside the budget
    for punct in (". ", "! ", "? "):
        idx = slice_.rfind(punct)
        if idx >= int(max_chars * 0.45):
            return slice_[: idx + 1].strip()

    # Otherwise end at the last whitespace boundary with an ellipsis
    ws_idx = slice_.rfind(" ")
    if ws_idx > 0:
        return slice_[:ws_idx].rstrip(" ,;:-") + "…"
    return slice_
