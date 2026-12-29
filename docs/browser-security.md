# Browser Security Policy (`docs/browser-security.md`)

Implemented in `backend/capture/security.py` and enforced in `PlaywrightCaptureBackend`.

## Egress Restrictions
- Only `http://` and `https://` schemes are permitted.
- Rejects `file://`, `javascript:`, `data:`, `ftp://`, credential-bearing URLs (`user:pass@host`), and malformed whitespace/control characters.
- Rejects `localhost`, `.localhost`, `.local`, `.internal`, `.arpa`, and cloud metadata hostnames (`metadata.google.internal`, `169.254.169.254`).
- Validates IPv4/IPv6 literals and DNS resolutions (`socket.getaddrinfo`), rejecting loopback, RFC1918 private, CGNAT (`100.64.0.0/10`), link-local, multicast, reserved, unspecified, and IPv4-mapped non-public addresses.

## Browser Isolation
- Each capture uses a fresh isolated Playwright browser context with `accept_downloads=False`, `permissions=[]`, `ignore_https_errors=False`, and the Chromium sandbox enabled.
- Every navigation, redirect, and subresource request passes through `context.route("**/*", _route_guard)`, aborting any request to a non-public destination.
- No personal browser sessions, cookies, `GITHUB_TOKEN`, or LLM API keys are exposed to the browser process.

## DNS Rebinding Limitation
Application-level DNS checks reduce risk, but full elimination of TOCTOU DNS rebinding requires network-level egress firewalling / dedicated proxy enforcement in production deployment environments.
