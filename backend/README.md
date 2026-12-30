# AuditLens Backend (FastAPI + Playwright + Multi-Agent Pipeline)

Autonomous multi-agent web auditor backend for **AuditLens**, streaming live progress and ranked Before → After fixes over Server-Sent Events (SSE).

## Architecture

- **Explorer Agent** (`app/agents/explorer.py`): Launches headless Chromium via Playwright, crawls the target URL + same-origin routes, captures viewport screenshots, rendered DOM, HTTP headers, `Set-Cookie` / browser cookies, inline & external JS bundles, console errors, and runs `axe-core` directly in-page.
- **Accessibility Agent** (`app/agents/accessibility.py`): Maps `axe-core` WCAG 2.1 AA violations, runs DOM heuristics, and optionally sends the captured screenshot to a Vision LLM (Gemini or GPT-4o) to catch visual contrast & broken UI issues.
- **Security Agent** (`app/agents/security.py`): Checks missing/weak HTTP security headers (`CSP`, `HSTS`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`), insecure cookies (`HttpOnly`, `Secure`, `SameSite`), mixed content, and leaked API keys/secrets in frontend JS bundles.
- **Fixer Agent** (`app/agents/fixer.py`): Deduplicates findings, ranks them (`critical` → `high` → `medium` → `low`), generates copy-ready Before → After patches (enhanced by Gemini/GPT-4o when configured, with deterministic fallbacks), and computes `security_score` and `a11y_score`.
- **GitHub PR Helper** (`app/agents/github_pr.py`): Bonus endpoint (`POST /api/audit/{job_id}/github-pr`) or optional `github_repo` parameter on `POST /api/audit` to auto-open a Pull Request with the Markdown patch report.

## Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

Set either `GEMINI_API_KEY` or `OPENAI_API_KEY` in `.env` (optional: the backend still performs full Playwright, `axe-core`, header, cookie, and JS secret audits deterministically without an LLM key).

## Run the Server

```bash
cd backend
.venv/bin/uvicorn app.main:app --reload --port 8000
```

To connect the Next.js dashboard in `frontend/`, set in `frontend/.env.local`:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

## API Endpoints

- `GET /health` — Service health & active LLM/GitHub status
- `POST /api/audit` — Start an audit (`{ "url": "https://example.com", "max_pages": 3, "include_vision": true }`)
- `GET /api/audit/{job_id}/stream` — SSE stream emitting `status`, `issue`, and `done` events
- `GET /api/audit/{job_id}` — Full JSON summary of an audit job
- `GET /api/audit/{job_id}/screenshot` — Captured primary PNG screenshot
- `POST /api/audit/{job_id}/github-pr` — Create a GitHub PR with the audit fix report

## Tests

```bash
cd backend
.venv/bin/pytest -v
```

## Deploying to Render

Playwright stores browsers in `~/.cache/ms-playwright` (`/opt/render/.cache/ms-playwright`) by default, which Render does **not** persist from the build stage to runtime. Use one of these two setups:

### Option 1: Docker Runtime (Recommended)
Uses [`backend/Dockerfile`](./Dockerfile), which installs Chromium and all required OS dependencies (`playwright install --with-deps chromium`) into `/ms-playwright`.
- **Root Directory:** `backend`
- **Language / Runtime:** `Docker`
- **Environment Variables:** `CORS_ORIGINS=https://auditlens-ecru.vercel.app,https://auditlens-ritwika.vercel.app`

### Option 2: Native Python Runtime
- **Environment Variables:**
  - `PLAYWRIGHT_BROWSERS_PATH=0` (stores Chromium inside the persisted `.venv` instead of `/opt/render/.cache`)
  - `CORS_ORIGINS=https://auditlens-ecru.vercel.app,https://auditlens-ritwika.vercel.app`
- **Build Command:** `pip install -r requirements.txt && playwright install chromium`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
