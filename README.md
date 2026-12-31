# 🔍 AuditLens — Multi-Agent Accessibility & Security Auditor

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)
[![Frontend](https://img.shields.io/badge/Frontend-Next.js_16_%7C_React_19-0284C7?style=for-the-badge&logo=react)](https://auditlens-ecru.vercel.app/)
[![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?style=for-the-badge&logo=fastapi)](https://auditlens-backend-j8a0.onrender.com/health)

> **Turn any URL into ranked findings and copy-ready fixes, live.**

**[🌐 Live Demo](https://auditlens-ecru.vercel.app/)** · **[💚 API Health](https://auditlens-backend-j8a0.onrender.com/health)**

---

## 📖 About

Web teams often juggle separate tools for accessibility and security, then work out each fix by hand. AuditLens unites discovery, prioritization and remediation in one streamed workflow.

### Key Pillars

1. **Deterministic core:** axe-core and rule-based checks work without an LLM.
2. **Actionable output:** deduplicated findings include Before/After patches.
3. **Visible progress:** agents report over Server-Sent Events (SSE).
4. **Bring your own key:** Gemini or OpenAI adds vision checks and tailored fixes; audit keys are never stored.

---

## 🌌 Features

| Area | Capabilities |
| --- | --- |
| **Exploration** | Playwright crawl of up to 10 same-origin pages |
| **Accessibility** | WCAG 2.1 AA checks, DOM heuristics, optional screenshot analysis |
| **Security** | Headers, cookies, mixed content, exposed JavaScript secrets |
| **Scoring** | 0–100 per category, critical-to-low ranking |
| **Export** | Markdown report, optional GitHub pull request |

---

## 📐 Architecture

```mermaid
flowchart TD
    UI[Next.js Dashboard] -->|Start audit| API[FastAPI]
    API --> E[Explorer]
    E --> A[Accessibility Agent]
    E --> S[Security Agent]
    A --> F[Fixer Agent]
    S --> F
    A -.-> LLM[Gemini / OpenAI]
    F -.-> LLM
    F -->|Findings| API
    API -->|SSE| UI
```

---

## 🚀 Getting Started

**Prerequisites:** Python 3.11+, Node.js 20+

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (new terminal)

```bash
cd frontend
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm install
npm run dev
```

Open [localhost:3000](http://localhost:3000). Without that variable, the UI runs on mock data.

---

## ⚙️ Configuration

| Variable (`backend/.env`) | Purpose | Default |
| --- | --- | --- |
| `LLM_PROVIDER` | `auto`, `gemini`, `openai`, `none` | `auto` |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | AI access | Empty |
| `GEMINI_MODEL` | Gemini model | `gemini-2.5-flash` |
| `OPENAI_MODEL` | OpenAI model | `gpt-4o` |
| `GITHUB_TOKEN` | PR creation | Empty |
| `CORS_ORIGINS` | Allowed frontend origins | Localhost ports |
| `PUBLIC_BASE_URL` | Response link base | Request URL |
| `PLAYWRIGHT_HEADLESS` | Headless browser | `true` |
| `MAX_CRAWL_PAGES` | Default page limit | `3` |
| `CRAWL_TIMEOUT_MS` | Navigation timeout | `20000` |
| `ARTIFACT_DIR` | Screenshots and artifacts | `backend/artifacts` |

---

## 🔌 API

| Method | Endpoint | Action |
| --- | --- | --- |
| `GET` | `/health` | Check status |
| `POST` | `/api/audit` | Start audit |
| `GET` | `/api/audit/{job_id}` | Fetch summary |
| `GET` | `/api/audit/{job_id}/stream` | Stream events |
| `GET` | `/api/audit/{job_id}/screenshot` | Get capture |
| `POST` | `/api/audit/{job_id}/github-pr` | Open PR |

---

## 🧪 Tests

```bash
(cd backend && source .venv/bin/activate && pytest -v)
(cd frontend && npm run lint && npm run build)
```

---

## 📦 Deployment

- **Render:** deploy `backend/` with Docker; set `CORS_ORIGINS` to the frontend origin and `PUBLIC_BASE_URL` to the API address.
- **Vercel:** deploy `frontend/`; set `NEXT_PUBLIC_API_URL` to the API address.

---

## 🛡️ Responsible Use

Audit only systems you own or may test. Review every suggestion before applying it.

---

## 📄 License

[MIT](LICENSE) © 2026 Ritwika Saha, Madhav Swami, Rachit
