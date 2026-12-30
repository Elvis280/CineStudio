"""Isolated Playwright Chromium capture backend with strict egress controls."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.capture.quality import classify_page_quality
from backend.capture.security import UnsafeURLError, validate_public_url
from backend.models.application import CaptureStatus, QualityClassification, ScreenshotRegion

logger = logging.getLogger(__name__)


@dataclass
class RawCaptureOutput:
    status: CaptureStatus
    final_url: str | None = None
    http_status: int | None = None
    screenshot_bytes: bytes | None = None
    width_px: int = 0
    height_px: int = 0
    page_title: str = ""
    visible_headings: list[str] = field(default_factory=list)
    visible_nav_labels: list[str] = field(default_factory=list)
    visible_button_labels: list[str] = field(default_factory=list)
    visible_input_labels: list[str] = field(default_factory=list)
    regions: list[ScreenshotRegion] = field(default_factory=list)
    quality: QualityClassification = QualityClassification.USABLE
    blocked_subresources: int = 0
    warnings: list[str] = field(default_factory=list)
    error_reason: str | None = None


_METADATA_SCRIPT = """() => {
  const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, 80);
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = window.getComputedStyle(el);
    return r.width >= 20 && r.height >= 16 && st.visibility !== 'hidden' && st.display !== 'none' && parseFloat(st.opacity) > 0.05;
  };
  const regions = [];
  const addRegions = (selector, kind, limit) => {
    let count = 0;
    for (const el of document.querySelectorAll(selector)) {
      if (count >= limit) break;
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.bottom < 0 || r.top > window.innerHeight * 2) continue;
      const label = clean(el.innerText || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '');
      if (!label) continue;
      regions.push({
        kind,
        label,
        x: Math.round(r.left + window.scrollX),
        y: Math.round(r.top + window.scrollY),
        width: Math.round(r.width),
        height: Math.round(r.height),
      });
      count += 1;
    }
  };
  addRegions('h1, h2, h3', 'heading', 6);
  addRegions('nav a, header a', 'nav', 6);
  addRegions('button, [role="button"]', 'button', 6);
  addRegions('main, [role="main"]', 'main', 2);

  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .filter(visible).map((e) => clean(e.innerText)).filter(Boolean).slice(0, 8);
  const nav = Array.from(document.querySelectorAll('nav a, header a'))
    .filter(visible).map((e) => clean(e.innerText)).filter(Boolean).slice(0, 8);
  const buttons = Array.from(document.querySelectorAll('button, [role="button"]'))
    .filter(visible).map((e) => clean(e.innerText || e.getAttribute('aria-label'))).filter(Boolean).slice(0, 8);
  const inputs = Array.from(document.querySelectorAll('input[type="text"], input[type="search"], input[type="email"], textarea'))
    .filter(visible).map((e) => clean(e.getAttribute('placeholder') || e.getAttribute('aria-label') || '')).filter(Boolean).slice(0, 6);
  const hasPassword = Array.from(document.querySelectorAll('input[type="password"]')).some(visible);
  const bodyText = clean((document.body && document.body.innerText) || '').slice(0, 1500);
  return {
    title: clean(document.title),
    headings, nav, buttons, inputs, hasPassword, bodyText, regions,
    scrollX: window.scrollX || 0,
    scrollY: window.scrollY || 0,
    innerW: window.innerWidth || 1280,
    innerH: window.innerHeight || 720,
    dpr: window.devicePixelRatio || 1,
  };
}"""


def normalize_regions(
    raw_regions: list[dict[str, Any]],
    *,
    width_px: int,
    height_px: int,
    device_scale_factor: float = 1.0,
) -> list[ScreenshotRegion]:
    """Convert DOM CSS pixels into screenshot-relative and normalized (0..1) bounding boxes."""
    out: list[ScreenshotRegion] = []
    safe_w = max(1, width_px)
    safe_h = max(1, height_px)
    for idx, r in enumerate(raw_regions):
        sx = float(r.get("x", 0)) * device_scale_factor
        sy = float(r.get("y", 0)) * device_scale_factor
        sw = float(r.get("width", 0)) * device_scale_factor
        sh = float(r.get("height", 0)) * device_scale_factor
        if sw <= 0 or sh <= 0 or sx >= safe_w or sy >= safe_h:
            continue
        cx = max(0.0, sx)
        cy = max(0.0, sy)
        cw = min(sw, safe_w - cx)
        ch = min(sh, safe_h - cy)
        out.append(
            ScreenshotRegion(
                region_id=f"reg_{r.get('kind', 'el')}_{idx}",
                kind=str(r.get("kind", "section")),
                label=str(r.get("label", ""))[:80],
                x=round(cx, 1),
                y=round(cy, 1),
                width=round(cw, 1),
                height=round(ch, 1),
                norm_x=round(cx / safe_w, 4),
                norm_y=round(cy / safe_h, 4),
                norm_width=round(cw / safe_w, 4),
                norm_height=round(ch / safe_h, 4),
            )
        )
    return out


class PlaywrightCaptureBackend:
    """Sandboxed, isolated Playwright Chromium capture engine."""

    async def capture_url(
        self,
        url: str,
        *,
        viewport_width: int = 1280,
        viewport_height: int = 720,
        device_scale_factor: float = 1.0,
        full_page: bool = False,
        navigation_timeout_ms: int = 20_000,
        screenshot_timeout_ms: int = 15_000,
    ) -> RawCaptureOutput:
        try:
            validated = validate_public_url(url, resolve_dns=True)
        except UnsafeURLError as exc:
            return RawCaptureOutput(status=CaptureStatus.BLOCKED, error_reason=str(exc))

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return RawCaptureOutput(
                status=CaptureStatus.FAILED,
                error_reason="Playwright is not installed in the active Python environment.",
            )

        blocked_sub = 0
        browser = None
        context = None
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(
                    viewport={"width": viewport_width, "height": viewport_height},
                    device_scale_factor=device_scale_factor,
                    accept_downloads=False,
                    permissions=[],
                    ignore_https_errors=False,
                    java_script_enabled=True,
                )

                async def _route_guard(route) -> None:
                    nonlocal blocked_sub
                    req_url = route.request.url
                    try:
                        validate_public_url(req_url, resolve_dns=True)
                        await route.continue_()
                    except UnsafeURLError:
                        blocked_sub += 1
                        await route.abort("blockedbyclient")

                await context.route("**/*", _route_guard)
                page = await context.new_page()
                page.set_default_navigation_timeout(navigation_timeout_ms)
                page.set_default_timeout(screenshot_timeout_ms)

                response = await page.goto(validated.normalized_url, wait_until="domcontentloaded")
                # Short deterministic settle for CSS/fonts without infinite waits
                await asyncio.sleep(1.0)
                final_url = page.url
                validate_public_url(final_url, resolve_dns=True)
                http_status = response.status if response else None

                meta = await page.evaluate(_METADATA_SCRIPT)
                png_bytes = await page.screenshot(full_page=full_page, type="png")
                width_px = int(round(viewport_width * device_scale_factor))
                height_px = int(round(viewport_height * device_scale_factor))
                regions = normalize_regions(
                    meta.get("regions", []),
                    width_px=width_px,
                    height_px=height_px,
                    device_scale_factor=device_scale_factor,
                )
                quality, q_warnings = classify_page_quality(
                    http_status=http_status,
                    page_title=meta.get("title", ""),
                    visible_text_sample=meta.get("bodyText", ""),
                    visible_headings=meta.get("headings", []),
                    has_password_input=bool(meta.get("hasPassword", False)),
                    byte_size=len(png_bytes),
                )
                status = CaptureStatus.COMPLETE if quality == QualityClassification.USABLE else CaptureStatus.SKIPPED
                return RawCaptureOutput(
                    status=status,
                    final_url=final_url,
                    http_status=http_status,
                    screenshot_bytes=png_bytes,
                    width_px=width_px,
                    height_px=height_px,
                    page_title=meta.get("title", ""),
                    visible_headings=meta.get("headings", []),
                    visible_nav_labels=meta.get("nav", []),
                    visible_button_labels=meta.get("buttons", []),
                    visible_input_labels=meta.get("inputs", []),
                    regions=regions,
                    quality=quality,
                    blocked_subresources=blocked_sub,
                    warnings=q_warnings,
                )
        except UnsafeURLError as exc:
            return RawCaptureOutput(
                status=CaptureStatus.BLOCKED,
                blocked_subresources=blocked_sub,
                error_reason=str(exc),
            )
        except Exception as exc:
            return RawCaptureOutput(
                status=CaptureStatus.FAILED,
                blocked_subresources=blocked_sub,
                error_reason=f"Capture error: {type(exc).__name__}: {exc}",
            )
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception as exc:
                    logger.debug("Could not close Playwright context: %s", type(exc).__name__)
            if browser is not None:
                try:
                    await browser.close()
                except Exception as exc:
                    logger.debug("Could not close Playwright browser: %s", type(exc).__name__)
