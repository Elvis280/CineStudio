"""High-level cached Screenshot Capture Service with freshness policy."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.capture.discovery import classify_candidate_url, discover_application_candidates
from backend.capture.playwright_capture import PlaywrightCaptureBackend
from backend.capture.security import UnsafeURLError, safe_screenshot_path, validate_public_url
from backend.config import Settings
from backend.models.application import (
    ApplicationDiscoveryResult,
    CaptureRequest,
    CaptureResult,
    CaptureStatus,
    DeploymentVersionStatus,
    ScreenshotArtifact,
)
from backend.models.repository import RepositoryProfile
from backend.storage.database import RepositoryDatabase


def compute_screenshot_cache_key(
    owner: str,
    repo: str,
    url: str,
    viewport_width: int,
    viewport_height: int,
    device_scale_factor: float,
    full_page: bool,
) -> str:
    raw = f"{owner.lower()}/{repo.lower()}|{url}|{viewport_width}x{viewport_height}@{device_scale_factor}|full={full_page}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class ScreenshotCaptureService:
    """Discovers, validates, captures, caches, and persists application screenshots."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        backend: PlaywrightCaptureBackend | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.backend = backend or PlaywrightCaptureBackend()
        self.cache_dir = Path(settings.screenshot_cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def discover(self, profile: RepositoryProfile, *, user_urls: list[str] | None = None) -> ApplicationDiscoveryResult:
        return discover_application_candidates(profile, user_urls=user_urls, resolve_dns=False)

    def _is_fresh(self, artifact: ScreenshotArtifact) -> bool:
        max_age = timedelta(hours=self.settings.screenshot_max_age_hours)
        captured = artifact.captured_at
        if captured.tzinfo is None:
            captured = captured.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - captured) <= max_age

    async def capture_for_repository(
        self,
        profile: RepositoryProfile,
        request: CaptureRequest,
    ) -> CaptureResult:
        owner = profile.identity.owner
        repo = profile.identity.repo
        urls_to_capture: list[tuple[str, str]] = []

        if request.urls:
            # Fail-closed policy: arbitrary user-supplied URL capture requires verified network-level egress control.
            if not (self.settings.allow_arbitrary_public_capture and self.settings.egress_proxy_verified):
                blocked_artifacts = [
                    ScreenshotArtifact(
                        artifact_id=f"shot:blocked:{hashlib.sha256(u.encode()).hexdigest()[:10]}",
                        identity=profile.identity,
                        commit_sha=profile.commit_sha,
                        cache_key=hashlib.sha256(u.encode()).hexdigest()[:24],
                        original_url=u,
                        discovery_source="user_supplied",
                        capture_status=CaptureStatus.BLOCKED,
                        error_reason=(
                            "Arbitrary user-supplied URL capture is disabled (fail-closed). "
                            "Set ALLOW_ARBITRARY_PUBLIC_CAPTURE=true and EGRESS_PROXY_VERIFIED=true "
                            "only after deploying network-level egress/DNS-rebinding controls."
                        ),
                    )
                    for u in request.urls[: request.max_pages]
                ]
                return CaptureResult(
                    identity=profile.identity,
                    commit_sha=profile.commit_sha,
                    status=CaptureStatus.BLOCKED,
                    artifacts=blocked_artifacts,
                    blocked_count=len(blocked_artifacts),
                    warnings=["Arbitrary URL capture blocked by fail-closed egress policy."],
                )
            for u in request.urls[: request.max_pages]:
                urls_to_capture.append((u, "user_supplied"))
        else:
            disc = self.discover(profile)
            allowed = [c for c in disc.candidates if c.is_allowed]
            for c in allowed[: request.max_pages]:
                urls_to_capture.append((c.normalized_url, c.source))

        artifacts: list[ScreenshotArtifact] = []
        cache_hits = 0
        blocked = 0
        skipped = 0
        failed = 0
        warnings: list[str] = []

        for raw_url, src in urls_to_capture:
            try:
                val = validate_public_url(raw_url, resolve_dns=False)
                norm_url = val.normalized_url
            except UnsafeURLError as exc:
                blocked += 1
                artifacts.append(
                    ScreenshotArtifact(
                        artifact_id=f"shot:blocked:{hashlib.sha256(raw_url.encode()).hexdigest()[:10]}",
                        identity=profile.identity,
                        commit_sha=profile.commit_sha,
                        cache_key=hashlib.sha256(raw_url.encode()).hexdigest()[:24],
                        original_url=raw_url,
                        discovery_source=src,
                        capture_status=CaptureStatus.BLOCKED,
                        error_reason=str(exc),
                    )
                )
                continue

            ck = compute_screenshot_cache_key(
                owner, repo, norm_url,
                request.viewport_width, request.viewport_height,
                request.device_scale_factor, request.full_page,
            )
            if not request.force_refresh:
                cached = self.database.get_screenshot_by_cache_key(ck)
                if (
                    cached is not None
                    and cached.capture_status == CaptureStatus.COMPLETE
                    and cached.screenshot_path
                    and Path(cached.screenshot_path).exists()
                    and self._is_fresh(cached)
                ):
                    artifacts.append(cached)
                    cache_hits += 1
                    continue

            raw_out = await self.backend.capture_url(
                norm_url,
                viewport_width=request.viewport_width,
                viewport_height=request.viewport_height,
                device_scale_factor=request.device_scale_factor,
                full_page=request.full_page,
                navigation_timeout_ms=int(self.settings.screenshot_timeout_seconds * 1000),
                screenshot_timeout_ms=int(self.settings.screenshot_timeout_seconds * 1000),
            )

            file_path: str | None = None
            if raw_out.screenshot_bytes and raw_out.status == CaptureStatus.COMPLETE:
                target = safe_screenshot_path(self.cache_dir, ck, "png")
                target.write_bytes(raw_out.screenshot_bytes)
                file_path = str(target)

            art = ScreenshotArtifact(
                artifact_id=f"shot:{owner.lower()}_{repo.lower()}:{ck[:12]}",
                identity=profile.identity,
                commit_sha=profile.commit_sha,
                cache_key=ck,
                original_url=norm_url,
                final_url=raw_out.final_url,
                discovery_source=src,
                page_classification=classify_candidate_url(raw_out.final_url or norm_url, owner=owner, repo=repo),
                capture_status=raw_out.status,
                quality_classification=raw_out.quality,
                deployment_version_status=DeploymentVersionStatus.UNKNOWN,
                is_live_capture=True,
                is_fixture=False,
                screenshot_path=file_path,
                width_px=raw_out.width_px,
                height_px=raw_out.height_px,
                viewport_width=request.viewport_width,
                viewport_height=request.viewport_height,
                device_scale_factor=request.device_scale_factor,
                page_title=raw_out.page_title,
                visible_headings=raw_out.visible_headings,
                visible_nav_labels=raw_out.visible_nav_labels,
                visible_button_labels=raw_out.visible_button_labels,
                visible_input_labels=raw_out.visible_input_labels,
                regions=raw_out.regions,
                blocked_subresources=raw_out.blocked_subresources,
                warnings=raw_out.warnings,
                error_reason=raw_out.error_reason,
            )
            self.database.save_screenshot_artifact(art)
            artifacts.append(art)
            warnings.extend(raw_out.warnings)
            if art.capture_status == CaptureStatus.BLOCKED:
                blocked += 1
            elif art.capture_status == CaptureStatus.SKIPPED:
                skipped += 1
            elif art.capture_status == CaptureStatus.FAILED:
                failed += 1

        if not artifacts:
            overall = CaptureStatus.SKIPPED
        elif any(a.capture_status == CaptureStatus.COMPLETE for a in artifacts):
            overall = CaptureStatus.COMPLETE if (failed == 0 and blocked == 0 and skipped == 0) else CaptureStatus.PARTIAL
        elif blocked == len(artifacts):
            overall = CaptureStatus.BLOCKED
        elif skipped == len(artifacts):
            overall = CaptureStatus.SKIPPED
        else:
            overall = CaptureStatus.FAILED

        return CaptureResult(
            identity=profile.identity,
            commit_sha=profile.commit_sha,
            status=overall,
            artifacts=artifacts,
            skipped_count=skipped,
            blocked_count=blocked,
            failed_count=failed,
            cache_hits=cache_hits,
            warnings=warnings,
        )
