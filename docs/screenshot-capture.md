# Secure Screenshot Capture (`docs/screenshot-capture.md`)

Implemented in `backend/capture/playwright_capture.py` and `backend/capture/capture_service.py`.

## API Endpoints
- `POST /api/repositories/{owner}/{repo}/applications/discover`
- `POST /api/repositories/{owner}/{repo}/screenshots/capture`
- `GET /api/repositories/{owner}/{repo}/screenshots`
- `GET /api/repositories/{owner}/{repo}/screenshots/{artifact_id}`
- `POST /api/repositories/{owner}/{repo}/screenshots/{artifact_id}/refresh`

## Metadata & Coordinate Normalization
Visible non-sensitive UI metadata (`title`, headings, navigation labels, button labels, input placeholders, `main` regions) is extracted via read-only DOM inspection — never cookies, localStorage, hidden values, or credentials. `normalize_regions()` scales CSS coordinates by `device_scale_factor` and emits both pixel coordinates and normalized `0..1` coordinates (`norm_x`, `norm_y`, `norm_width`, `norm_height`).

## Quality Checks
`backend/capture/quality.py` detects `blank_page`, `loading_screen`, `error_page`, `login_wall`, `captcha_screen`, and `consent_overlay`. CAPTCHAs, login walls, and cookie consent banners are never bypassed or auto-accepted.

## Caching & Version Status
Artifacts are persisted in SQLite (`screenshot_artifacts`) under safe SHA-256 filenames in `data/screenshots/`. Because live deployments change independently of repository commits, `deployment_version_status` defaults to `unknown` and cached captures respect `SCREENSHOT_MAX_AGE_HOURS`.
