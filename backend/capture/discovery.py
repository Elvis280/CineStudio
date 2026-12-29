"""Application URL discovery, classification, and deterministic ranking."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit

from backend.capture.security import UnsafeURLError, validate_public_url
from backend.models.application import (
    ApplicationCandidate,
    ApplicationDiscoveryResult,
    CandidateClassification,
)
from backend.models.repository import RepositoryProfile

_MD_LINK_RE = re.compile(r"\[([^\]]{1,120})\]\((https?://[^\s)]+)\)")
_BARE_URL_RE = re.compile(r"(?<![(\"])(https?://[A-Za-z0-9._~:/?#\[\]@!$&'*+,;=%-]+)")

_DOWNLOAD_EXTS = (".zip", ".tar.gz", ".whl", ".exe", ".dmg", ".msi", ".deb", ".rpm", ".pdf")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def _candidate_id(url: str, source: str) -> str:
    return f"cand:{hashlib.sha256(f'{source}:{url}'.encode('utf-8')).hexdigest()[:12]}"


def classify_candidate_url(
    url: str,
    *,
    owner: str,
    repo: str,
    anchor_text: str = "",
) -> CandidateClassification:
    """Classify a candidate URL using URL structure and surrounding anchor context."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    text = f"{anchor_text} {path} {host}".lower()

    if host in {"github.com", "www.github.com"}:
        return CandidateClassification.REPOSITORY_PAGE
    if any(path.endswith(ext) for ext in _IMAGE_EXTS):
        return CandidateClassification.STATIC_SCREENSHOT
    if any(path.endswith(ext) for ext in _DOWNLOAD_EXTS):
        return CandidateClassification.DOWNLOAD_LINK
    if host.startswith("api.") or "/api/" in path or path.endswith((".json", "/openapi.json", "/graphql")):
        return CandidateClassification.API_ENDPOINT
    if any(k in text for k in ("playground", "sandbox", "codesandbox", "stackblitz", "codepen", "repl")):
        return CandidateClassification.INTERACTIVE_PLAYGROUND
    if (
        host.startswith("docs.")
        or "readthedocs" in host
        or "palletsprojects" in host
        or "/docs" in path
        or any(k in text for k in ("documentation", "docs", "api reference", "manual", "guide"))
    ):
        return CandidateClassification.DOCUMENTATION
    if any(k in text for k in ("live demo", "try it", "live app", "web app", "demo", "hosted app", "launch app")):
        return CandidateClassification.LIVE_APPLICATION
    if host.endswith(("vercel.app", "netlify.app", "github.io", "onrender.com", "fly.dev", "pages.dev")):
        return CandidateClassification.LIVE_APPLICATION
    if repo.lower() in host or repo.lower() in path or owner.lower() in host:
        return CandidateClassification.MARKETING_LANDING
    return CandidateClassification.UNRELATED_WEBSITE


def _score_candidate(classification: CandidateClassification, source: str, anchor_text: str) -> float:
    base = {
        CandidateClassification.LIVE_APPLICATION: 0.92,
        CandidateClassification.INTERACTIVE_PLAYGROUND: 0.86,
        CandidateClassification.MARKETING_LANDING: 0.65,
        CandidateClassification.DOCUMENTATION: 0.52,
        CandidateClassification.API_ENDPOINT: 0.25,
        CandidateClassification.REPOSITORY_PAGE: 0.10,
        CandidateClassification.STATIC_SCREENSHOT: 0.15,
        CandidateClassification.DOWNLOAD_LINK: 0.05,
        CandidateClassification.UNRELATED_WEBSITE: 0.05,
    }[classification]
    src_bonus = {
        "user_supplied": 0.15,
        "github_homepage": 0.10,
        "github_pages": 0.06,
        "readme_link": 0.04,
    }.get(source, 0.0)
    if any(k in anchor_text.lower() for k in ("live", "demo", "try")):
        src_bonus += 0.05
    return round(min(1.0, base + src_bonus), 3)


def discover_application_candidates(
    profile: RepositoryProfile,
    *,
    user_urls: list[str] | None = None,
    resolve_dns: bool = False,
) -> ApplicationDiscoveryResult:
    """Discover, validate, classify, and rank candidate application URLs from repository evidence."""
    owner = profile.identity.owner
    repo = profile.identity.repo
    seen: set[str] = set()
    candidates: list[ApplicationCandidate] = []
    rejected_count = 0

    def add(raw_url: str, source: str, anchor: str = "", excerpt: str = "") -> None:
        nonlocal rejected_count
        url = (raw_url or "").strip().rstrip(".,;)")
        if not url:
            return
        try:
            validated = validate_public_url(url, resolve_dns=resolve_dns)
            norm = validated.normalized_url
            is_allowed = True
            reason = None
        except UnsafeURLError as exc:
            norm = url
            is_allowed = False
            reason = str(exc)
            rejected_count += 1

        if norm in seen:
            return
        seen.add(norm)
        cls = classify_candidate_url(norm, owner=owner, repo=repo, anchor_text=anchor)
        score = _score_candidate(cls, source, anchor) if is_allowed else 0.0
        candidates.append(
            ApplicationCandidate(
                candidate_id=_candidate_id(norm, source),
                url=url,
                normalized_url=norm,
                classification=cls,
                source=source,
                anchor_text=anchor[:120],
                evidence_excerpt=excerpt[:200],
                rank_score=score,
                is_allowed=is_allowed,
                rejection_reason=reason,
            )
        )

    # 1. Explicit user-supplied URLs
    for u in user_urls or []:
        add(u, "user_supplied", anchor="user supplied", excerpt="Explicit capture request URL")

    # 2. GitHub homepage metadata
    if profile.metadata.homepage_url:
        add(
            profile.metadata.homepage_url,
            "github_homepage",
            anchor="homepage",
            excerpt="Repository metadata homepage_url",
        )
    for dep_url in profile.deployment_urls or []:
        add(dep_url, "github_pages", anchor="deployment", excerpt="Profile deployment_urls metadata")

    # 3. README markdown & bare URLs (capped to prevent noisy crawling)
    readme = profile.readme or ""
    for match in _MD_LINK_RE.finditer(readme):
        anchor, link = match.group(1), match.group(2)
        if len(candidates) >= 40:
            break
        add(link, "readme_link", anchor=anchor, excerpt=match.group(0))
    for match in _BARE_URL_RE.finditer(readme):
        if len(candidates) >= 50:
            break
        add(match.group(1), "readme_link", anchor="", excerpt=match.group(1))

    candidates.sort(key=lambda c: (-int(c.is_allowed), -c.rank_score, c.normalized_url))
    best = next(
        (
            c.normalized_url
            for c in candidates
            if c.is_allowed
            and c.classification
            in {
                CandidateClassification.LIVE_APPLICATION,
                CandidateClassification.INTERACTIVE_PLAYGROUND,
                CandidateClassification.MARKETING_LANDING,
            }
        ),
        None,
    )
    notes: list[str] = []
    if best is None:
        notes.append("No high-confidence live deployed application URL discovered; documentation or architecture fallbacks recommended.")

    return ApplicationDiscoveryResult(
        identity=profile.identity,
        commit_sha=profile.commit_sha,
        candidates=candidates,
        rejected_count=rejected_count,
        best_application_url=best,
        notes=notes,
    )
