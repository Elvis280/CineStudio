"""Strict URL, DNS, IP, redirect, and subresource security policy for screenshot capture."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

ALLOWED_SCHEMES = frozenset({"http", "https"})

BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
})

BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".arpa",
    ".home.arpa",
)

# Extra non-public IPv4 networks (CGNAT, benchmarking, TEST-NETs)
_EXTRA_BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("169.254.169.254/32"),
)


class UnsafeURLError(ValueError):
    """Raised when a URL fails public egress validation."""


@dataclass(frozen=True)
class ValidatedDestination:
    original_url: str
    normalized_url: str
    scheme: str
    hostname: str
    port: int
    resolved_ips: tuple[str, ...]


def is_public_ip(ip_str: str) -> bool:
    """Return True only if the address is globally routable public IPv4/IPv6."""
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False

    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    ):
        return False

    if isinstance(addr, ipaddress.IPv4Address):
        for net in _EXTRA_BLOCKED_NETWORKS:
            if addr in net:
                return False
    return True


def _default_resolver(hostname: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0]:
            ips.append(str(sockaddr[0]))
    return list(dict.fromkeys(ips))


def validate_public_url(
    url: str,
    *,
    resolve_dns: bool = True,
    resolver: Callable[[str, int], list[str]] | None = None,
) -> ValidatedDestination:
    """Validate that a URL is a public HTTP/HTTPS destination without credentials or private IPs."""
    raw = (url or "").strip()
    if not raw:
        raise UnsafeURLError("URL is empty.")
    if any(ch in raw for ch in ("\r", "\n", "\t", " ")):
        raise UnsafeURLError("URL contains disallowed whitespace or control characters.")

    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"Disallowed URL scheme '{scheme or '<none>'}'. Only http/https allowed.")

    if parsed.username is not None or parsed.password is not None:
        raise UnsafeURLError("Credential-bearing URLs are prohibited.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeURLError("URL is missing a hostname.")

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(BLOCKED_SUFFIXES):
        raise UnsafeURLError(f"Blocked internal/reserved hostname '{hostname}'.")

    try:
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeURLError(f"Invalid URL port: {exc}") from exc

    resolved_ips: list[str] = []
    # Check if hostname is already an IP literal (parse separately so UnsafeURLError is never swallowed)
    ip_literal = None
    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if not is_public_ip(str(ip_literal)):
            raise UnsafeURLError(f"Blocked non-public IP literal '{hostname}'.")
        resolved_ips = [str(ip_literal)]
    elif resolve_dns:
        # Domain name — resolve DNS and verify every returned IP is public
        fn = resolver or _default_resolver
        try:
            ips = fn(hostname, port)
        except OSError as exc:
            raise UnsafeURLError(f"DNS resolution failed for '{hostname}': {exc}") from exc
        if not ips:
            raise UnsafeURLError(f"DNS returned no addresses for '{hostname}'.")
        for ip in ips:
            if not is_public_ip(ip):
                raise UnsafeURLError(
                    f"Hostname '{hostname}' resolved to non-public address '{ip}'."
                )
        resolved_ips = list(ips)

    # Strip fragment; preserve path and query
    normalized = urlunsplit((scheme, parsed.netloc.lower(), parsed.path or "/", parsed.query, ""))
    return ValidatedDestination(
        original_url=raw,
        normalized_url=normalized,
        scheme=scheme,
        hostname=hostname,
        port=port,
        resolved_ips=tuple(resolved_ips),
    )


def safe_screenshot_path(base_dir: Path, cache_key: str, ext: str = "png") -> Path:
    """Build a safe screenshot output path strictly contained within base_dir."""
    safe_ext = "".join(c for c in ext.lower() if c.isalnum()) or "png"
    digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:24]
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / f"{digest}.{safe_ext}").resolve()
    if base_resolved not in candidate.parents:
        raise UnsafeURLError("Rejected screenshot path outside cache directory.")
    return candidate
