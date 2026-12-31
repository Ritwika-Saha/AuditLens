# AuditLens

AuditLens is a full-stack web auditing tool that combines Playwright, axe-core,
and optional Gemini or OpenAI assistance to identify accessibility and security
issues. It streams live agent progress, produces ranked findings, and generates
copy-ready Before/After fixes.

## Features

- Crawls a target URL and same-origin pages with Playwright.
- Checks WCAG 2.1 AA accessibility violations with axe-core.
- Reviews security headers, cookies, mixed content, and frontend JavaScript for
  leaked secrets.
- Scores accessibility and security findings from 0 to 100.
- Streams live status and findings through Server-Sent Events (SSE).
- Generates ranked Before/After code patches.
- Optionally creates a GitHub pull request containing the audit report.

## Architecture

| Component | Responsibility |
| --- | --- |
| `frontend/` | Next.js dashboard for starting audits and displaying live results. |
| `backend/` | FastAPI service with Playwright crawling and the audit agent pipeline. |
| Explorer | Captures pages, DOM, screenshots, headers, cookies, console errors, and JS assets. |
| Accessibility agent | Runs axe-core and DOM checks, with optional Vision LLM analysis. |
| Security agent | Checks headers, cookies, mixed content, and exposed secrets. |
| Fixer agent | Deduplicates and ranks findings, then creates fix suggestions. |

## Requirements

- Python 3.11+
- Node.js 20+
- Chromium installed by Playwright

## Quick Start

### 1. Configure and start the backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

Edit `backend/.env` as needed. An LLM key is optional; the deterministic audit
pipeline works without one.

Start the API:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The API health endpoint is available at
[http://localhost:8000/health](http://localhost:8000/health).

### 2. Start the frontend

In a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

If `.env.example` is not present, create `frontend/.env.local` with:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Open [http://localhost:3000](http://localhost:3000) and enter a public HTTP or
HTTPS URL to audit.

## Configuration

Backend settings are loaded from `backend/.env`:

| Variable | Description | Default |
| --- | --- | --- |
| `LLM_PROVIDER` | `auto`, `gemini`, `openai`, or `none` | `auto` |
| `GEMINI_API_KEY` | Google Gemini API key | Empty |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `OPENAI_API_KEY` | OpenAI API key | Empty |
| `OPENAI_MODEL` | OpenAI model name | `gpt-4o` |
| `GITHUB_TOKEN` | Token used for GitHub PR creation | Empty |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins | Localhost ports |
| `PUBLIC_BASE_URL` | Public backend URL used in API and SSE links | Request base URL |
| `PLAYWRIGHT_HEADLESS` | Run Chromium in headless mode | `true` |
| `MAX_CRAWL_PAGES` | Default crawl page limit | `3` |
| `CRAWL_TIMEOUT_MS` | Page navigation timeout | `20000` |
| `ARTIFACT_DIR` | Directory for screenshots and audit artifacts | `backend/artifacts` |

Frontend settings:

| Variable | Description |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | Base URL of the FastAPI backend |

Never commit API keys or GitHub tokens.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Backend and integration health |
| `POST` | `/api/audit` | Start an audit |
| `GET` | `/api/audit/{job_id}/stream` | Stream audit events with SSE |
| `GET` | `/api/audit/{job_id}` | Retrieve the final audit summary |
| `GET` | `/api/audit/{job_id}/screenshot` | Retrieve the captured screenshot |
| `POST` | `/api/audit/{job_id}/github-pr` | Create a GitHub PR with the audit report |

Example audit request:

```bash
curl -X POST http://localhost:8000/api/audit \
  -H "Content-Type: application/json" \
  -d '{"url":"https://example.com","max_pages":3,"include_vision":true}'
```

## Tests

Run the backend test suite:

```bash
cd backend
source .venv/bin/activate
pytest -v
```

Run frontend lint and build checks:

```bash
cd frontend
npm run lint
npm run build
```

## Deployment

The backend includes a Docker image with Chromium dependencies:

```bash
cd backend
docker build -t auditlens-backend .
docker run --env-file .env -p 8000:8000 auditlens-backend
```

Deploy the Next.js app separately to Vercel or another Node.js host. Set
`NEXT_PUBLIC_API_URL` to the public backend URL and add that frontend origin to
the backend `CORS_ORIGINS` setting.
