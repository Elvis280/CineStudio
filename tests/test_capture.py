"""Automated unit & integration tests for Milestone 7: Application Discovery & Secure Screenshot Capture."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from backend.capture.capture_service import ScreenshotCaptureService
from backend.capture.discovery import classify_candidate_url, discover_application_candidates
from backend.capture.playwright_capture import RawCaptureOutput, normalize_regions
from backend.capture.quality import classify_page_quality
from backend.capture.security import UnsafeURLError, is_public_ip, safe_screenshot_path, validate_public_url
from backend.config import Settings
from backend.main import create_app
from backend.models.application import (
    CandidateClassification,
    CaptureRequest,
    CaptureStatus,
    QualityClassification,
    ScreenshotRegion,
)
from backend.models.repository import IndexingStatus, RepositoryIdentity, RepositoryMetadata, RepositoryProfile
from backend.storage.database import RepositoryDatabase


def _sample_profile() -> RepositoryProfile:
    ident = RepositoryIdentity(owner="demo", repo="webapp", canonical_url="https://github.com/demo/webapp")
    return RepositoryProfile(
        identity=ident,
        commit_sha="deadbeef1234",
        status=IndexingStatus.COMPLETE,
        description="A sample web app",
        metadata=RepositoryMetadata(
            identity=ident,
            default_branch="main",
            commit_sha="deadbeef1234",
            homepage_url="https://webapp.vercel.app",
        ),
        readme=(
            "# WebApp\n"
            "[Live Demo](https://webapp.vercel.app)\n"
            "[Docs](https://docs.webapp.example.com/guide)\n"
            "[Source](https://github.com/demo/webapp)\n"
            "[Bad Local](http://127.0.0.1:8080/admin)\n"
            "[Archive](https://example.com/app.zip)\n"
        ),
    )


def _settings(tmp_path: Path, max_age_hours: float = 24.0) -> Settings:
    return Settings(
        github_token=None,
        database_path=tmp_path / "test.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        screenshot_cache_dir=tmp_path / "shots",
        screenshot_max_age_hours=max_age_hours,
        allow_arbitrary_public_capture=True,
        egress_proxy_verified=True,
    )


class FakeCaptureBackend:
    def __init__(self, status: CaptureStatus = CaptureStatus.COMPLETE) -> None:
        self.calls: list[str] = []
        self.status = status

    async def capture_url(self, url: str, **kwargs) -> RawCaptureOutput:
        self.calls.append(url)
        return RawCaptureOutput(
            status=self.status,
            final_url=url,
            http_status=200,
            screenshot_bytes=b"\x89PNG\r\n\x1a\n" + b"0" * 2048,
            width_px=1280,
            height_px=720,
            page_title="WebApp Demo",
            visible_headings=["Welcome to WebApp"],
            visible_button_labels=["Get Started"],
            regions=[
                ScreenshotRegion(
                    region_id="reg_heading_0",
                    kind="heading",
                    label="Welcome to WebApp",
                    x=100, y=120, width=480, height=64,
                    norm_x=0.0781, norm_y=0.1667, norm_width=0.375, norm_height=0.0889,
                )
            ],
            quality=QualityClassification.USABLE,
        )


UNSAFE_CAPTURE_URLS = ['file:///etc/passwd',
 'javascript:alert(1)',
 'ftp://example.com/file',
 'https://user:pass@example.com/',
 'http://localhost:3000/',
 'http://127.0.0.1/secret',
 'http://10.0.0.5/internal',
 'http://172.16.0.1/internal',
 'http://192.168.1.1/router',
 'http://169.254.169.254/latest/meta-data/',
 'http://metadata.google.internal/computeMetadata/v1/',
 'http://[::1]/',
 'http://0.0.0.0/']

def _assert_capture_rejected(urls):
    accepted=[]
    for url in urls:
        try: validate_public_url(url,resolve_dns=False)
        except UnsafeURLError: continue
        accepted.append(url)
    assert not accepted, f"Unsafe screenshot targets accepted: {accepted}"

def test_capture_rejects_unsafe_schemes_and_credentials():
    _assert_capture_rejected(UNSAFE_CAPTURE_URLS[:4])

def test_capture_rejects_private_loopback_and_metadata_addresses():
    _assert_capture_rejected(UNSAFE_CAPTURE_URLS[4:])


def test_dns_rebinding_blocks_private_resolution() -> None:
    def evil_resolver(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    with pytest.raises(UnsafeURLError, match="non-public address"):
        validate_public_url("https://rebind.example.com", resolve_dns=True, resolver=evil_resolver)

    def public_resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    ok = validate_public_url("https://example.com", resolve_dns=True, resolver=public_resolver)
    assert ok.resolved_ips == ("93.184.216.34",)
    assert is_public_ip("93.184.216.34") is True
    assert is_public_ip("100.64.0.1") is False


def test_safe_screenshot_path_rejects_escape(tmp_path: Path) -> None:
    p = safe_screenshot_path(tmp_path, "../../etc/passwd", "png")
    assert tmp_path.resolve() in p.parents


def test_discovery_classifies_ranks_and_rejects_unsafe() -> None:
    res = discover_application_candidates(_sample_profile())
    assert res.rejected_count == 1
    assert res.best_application_url == "https://webapp.vercel.app/"
    by_url = {c.normalized_url: c for c in res.candidates}
    assert by_url["https://webapp.vercel.app/"].classification == CandidateClassification.LIVE_APPLICATION
    assert by_url["https://docs.webapp.example.com/guide"].classification == CandidateClassification.DOCUMENTATION
    assert by_url["https://github.com/demo/webapp"].classification == CandidateClassification.REPOSITORY_PAGE
    assert by_url["https://example.com/app.zip"].classification == CandidateClassification.DOWNLOAD_LINK
    assert classify_candidate_url("https://play.example.com/playground", owner="a", repo="b") == CandidateClassification.INTERACTIVE_PLAYGROUND


def test_quality_checks_and_region_normalization() -> None:
    q_cap, _ = classify_page_quality(http_status=200, page_title="Verify you are human", visible_text_sample="Cloudflare Turnstile", visible_headings=[])
    assert q_cap == QualityClassification.CAPTCHA_SCREEN

    q_login, _ = classify_page_quality(http_status=200, page_title="Sign In", visible_text_sample="Enter your password", visible_headings=["Sign In"], has_password_input=True)
    assert q_login == QualityClassification.LOGIN_WALL

    q_err, _ = classify_page_quality(http_status=404, page_title="404 Not Found", visible_text_sample="Not found", visible_headings=[])
    assert q_err == QualityClassification.ERROR_PAGE

    q_consent, warns = classify_page_quality(http_status=200, page_title="App", visible_text_sample="We use cookies to improve your experience. Welcome to the public dashboard.", visible_headings=["Dashboard"])
    assert q_consent == QualityClassification.CONSENT_OVERLAY
    assert warns

    regs = normalize_regions(
        [{"kind": "button", "label": "Run", "x": 100, "y": 50, "width": 200, "height": 40}],
        width_px=2560, height_px=1440, device_scale_factor=2.0,
    )
    assert len(regs) == 1
    assert regs[0].x == 200.0 and regs[0].width == 400.0
    assert regs[0].norm_x == round(200 / 2560, 4)


@pytest.mark.asyncio
async def test_capture_service_cache_freshness_and_api(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_age_hours=24.0)
    backend = FakeCaptureBackend()
    app = create_app(settings=settings, capture_backend=backend)
    db: RepositoryDatabase = app.state.database
    db.initialize()
    profile = _sample_profile()
    db.save_profile(profile)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_disc = await client.post("/api/repositories/demo/webapp/applications/discover")
        assert r_disc.status_code == 200
        assert r_disc.json()["best_application_url"] == "https://webapp.vercel.app/"

        # First capture hits backend
        r_cap1 = await client.post("/api/repositories/demo/webapp/screenshots/capture", json={"urls": ["https://webapp.vercel.app"], "max_pages": 1})
        assert r_cap1.status_code == 200
        assert r_cap1.json()["status"] == "complete"
        assert r_cap1.json()["cache_hits"] == 0
        art_id = r_cap1.json()["artifacts"][0]["artifact_id"]
        assert r_cap1.json()["artifacts"][0]["deployment_version_status"] == "unknown"

        # Second capture reuses fresh cache
        r_cap2 = await client.post("/api/repositories/demo/webapp/screenshots/capture", json={"urls": ["https://webapp.vercel.app"], "max_pages": 1})
        assert r_cap2.status_code == 200
        assert r_cap2.json()["cache_hits"] == 1
        assert len(backend.calls) == 1

        # Refresh bypasses cache
        r_ref = await client.post(f"/api/repositories/demo/webapp/screenshots/{art_id}/refresh")
        assert r_ref.status_code == 200
        assert len(backend.calls) == 2

        # List & get
        r_list = await client.get("/api/repositories/demo/webapp/screenshots")
        assert r_list.status_code == 200
        assert len(r_list.json()) == 1

        # Blocked private URL via API
        r_blk = await client.post("/api/repositories/demo/webapp/screenshots/capture", json={"urls": ["http://127.0.0.1:9000"]})
        assert r_blk.status_code == 200
        assert r_blk.json()["status"] == "blocked"
