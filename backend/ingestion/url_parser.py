"""Strict validation and normalization for public GitHub repository URLs."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from backend.models.repository import RepositoryIdentity

ALLOWED_HOSTS = frozenset({"github.com", "www.github.com"})
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_RESERVED_OWNERS = frozenset(
    {
        "about",
        "account",
        "collections",
        "contact",
        "explore",
        "features",
        "issues",
        "login",
        "logout",
        "marketplace",
        "new",
        "notifications",
        "orgs",
        "pricing",
        "pulls",
        "search",
        "security",
        "settings",
        "signup",
        "site",
        "sponsors",
        "topics",
        "trending",
    }
)


class InvalidGitHubURLError(ValueError):
    """Raised when a user-supplied URL is not a valid public GitHub repository URL."""


def parse_github_url(raw_url: str) -> RepositoryIdentity:
    """Validate and normalize a public GitHub repository URL.

    Accepts URLs like:
      - https://github.com/owner/repo
      - https://github.com/owner/repo/
      - https://github.com/owner/repo.git
      - http://github.com/owner/repo
      - https://www.github.com/owner/repo

    Rejects malformed URLs, embedded credentials, non-GitHub hosts,
    query strings/fragments, and non-repository paths (e.g. /issues, /tree/...).
    """
    if not isinstance(raw_url, str):
        raise InvalidGitHubURLError("Repository URL must be a string.")

    candidate = raw_url.strip()
    if not candidate:
        raise InvalidGitHubURLError("Repository URL cannot be empty.")

    if any(ch.isspace() for ch in candidate):
        raise InvalidGitHubURLError("Repository URL must not contain whitespace.")

    parsed = urlsplit(candidate)

    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidGitHubURLError("Only http and https GitHub repository URLs are supported.")

    if parsed.username or parsed.password:
        raise InvalidGitHubURLError("Repository URL must not contain embedded credentials.")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise InvalidGitHubURLError(f"Unsupported host '{host or 'missing'}'. Only github.com is allowed.")

    if parsed.port is not None:
        raise InvalidGitHubURLError("Custom ports are not allowed in GitHub repository URLs.")

    if parsed.query or parsed.fragment:
        raise InvalidGitHubURLError("Repository URL must not contain query parameters or fragments.")

    path = parsed.path.strip("/")
    segments = [seg for seg in path.split("/") if seg]
    if len(segments) != 2:
        raise InvalidGitHubURLError(
            "URL must point to a GitHub repository root (https://github.com/<owner>/<repo>)."
        )

    owner, repo = segments[0], segments[1]

    if repo.lower().endswith(".git"):
        repo = repo[:-4]

    if not owner or not _OWNER_RE.match(owner) or owner.lower() in _RESERVED_OWNERS:
        raise InvalidGitHubURLError(f"Invalid GitHub owner name: '{owner}'.")

    if not repo or repo in {".", ".."} or not _REPO_RE.match(repo):
        raise InvalidGitHubURLError(f"Invalid GitHub repository name: '{repo}'.")

    canonical_url = f"https://github.com/{owner}/{repo}"
    return RepositoryIdentity(owner=owner, repo=repo, canonical_url=canonical_url)
