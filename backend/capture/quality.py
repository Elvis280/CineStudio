"""Heuristic screenshot quality checks (never bypasses consent, auth, or CAPTCHA)."""

from __future__ import annotations

import re

from backend.models.application import QualityClassification

_CAPTCHA_RE = re.compile(r"\b(captcha|recaptcha|hcaptcha|verify you are human|cloudflare|turnstile)\b", re.I)
_LOGIN_RE = re.compile(r"\b(sign in|log in|login to continue|enter your password|create an account)\b", re.I)
_ERROR_RE = re.compile(r"\b(404 not found|500 internal server error|502 bad gateway|503 service unavailable|page not found|deployment not found)\b", re.I)
_LOADING_RE = re.compile(r"\b(loading\.\.\.|please wait|initializing app)\b", re.I)
_CONSENT_RE = re.compile(r"\b(we use cookies|accept all cookies|cookie preferences|privacy choices)\b", re.I)


def classify_page_quality(
    *,
    http_status: int | None,
    page_title: str,
    visible_text_sample: str,
    visible_headings: list[str],
    has_password_input: bool = False,
    byte_size: int = 0,
) -> tuple[QualityClassification, list[str]]:
    """Classify whether a captured page is usable or blocked/unusable."""
    warnings: list[str] = []
    combined = f"{page_title}\n{visible_text_sample[:2000]}"

    if http_status is not None and http_status >= 400:
        if http_status in {401, 403}:
            return QualityClassification.LOGIN_WALL, [f"HTTP {http_status} authentication/access restriction."]
        return QualityClassification.ERROR_PAGE, [f"HTTP {http_status} returned by target URL."]

    if byte_size > 0 and byte_size < 1_500 and not visible_headings:
        return QualityClassification.BLANK_PAGE, ["Captured image is nearly blank or empty."]

    if _CAPTCHA_RE.search(combined):
        return QualityClassification.CAPTCHA_SCREEN, ["CAPTCHA or anti-bot gate detected; not bypassed."]

    if has_password_input or (_LOGIN_RE.search(combined) and len(visible_headings) <= 2):
        return QualityClassification.LOGIN_WALL, ["Login wall detected; authenticated capture is disabled."]

    if _ERROR_RE.search(page_title) or _ERROR_RE.search(visible_text_sample[:600]):
        return QualityClassification.ERROR_PAGE, ["Error page detected in visible heading/body text."]

    if len(visible_text_sample.strip()) < 40 and _LOADING_RE.search(combined):
        return QualityClassification.LOADING_SCREEN, ["Page appears stuck on a loading screen."]

    if len(visible_text_sample.strip()) < 15 and not visible_headings:
        return QualityClassification.BLANK_PAGE, ["Page has negligible visible text or headings."]

    if _CONSENT_RE.search(visible_text_sample[:1200]):
        warnings.append("Cookie consent overlay detected; left untouched to respect privacy policy.")
        return QualityClassification.CONSENT_OVERLAY, warnings

    return QualityClassification.USABLE, warnings
