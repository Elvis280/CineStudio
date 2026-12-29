# Local Development (`docs/local-development.md`)

## 1. Backend
```powershell
.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8010
```
*(Or port `8000` if unused — update `frontend/vite.config.ts` proxy target to match.)*

## 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://127.0.0.1:5173`. Vite proxies `/api` and `/health` to the backend.

## 3. Production Build & Tests
```powershell
# Backend Python tests (119 tests)
.venv\Scripts\pytest.exe -q

# Renderer & frontend JS tests (23 tests)
node --test renderer/tests/characterEngine.test.mjs renderer/tests/vectorMascot.test.mjs renderer/tests/visualEngine.test.mjs renderer/tests/stickmanEngine.test.mjs frontend/tests/urlValidator.test.mjs

# Frontend TypeScript & Vite build
cd frontend && npm run build
```

## Security Notes
- `/api/videos/jobs/{job_id}/video` serves only validated job-owned `video/final.mp4` files with HTTP byte-range support.
- Public job responses redact absolute local filesystem paths (`output_dir: ""`).
- Arbitrary live screenshot capture remains fail-closed unless `ALLOW_ARBITRARY_PUBLIC_CAPTURE=true` and `EGRESS_PROXY_VERIFIED=true` with verified network-level DNS/egress controls.
