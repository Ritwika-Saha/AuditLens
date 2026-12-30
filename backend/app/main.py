"""FastAPI entrypoint for the AuditLens multi-agent backend."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError

from app.config import get_settings
from app.models import (
    AuditJobSummary,
    AuditRequest,
    AuditStartResponse,
    GitHubPRRequest,
    GitHubPRResponse,
)
from app.orchestrator import AuditOrchestrator


def create_app(orchestrator: AuditOrchestrator | None = None) -> FastAPI:
    orch = orchestrator or AuditOrchestrator(settings=get_settings())
    settings = orch.settings

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Multi-agent Accessibility & Security web auditor powered by Playwright, axe-core, and Gemini/GPT-4o.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "llm_provider": settings.active_llm_provider,
            "github_configured": "true" if bool(settings.github_token.strip()) else "false",
        }

    @app.post("/api/audit", response_model=AuditStartResponse)
    async def start_audit(payload: AuditRequest, request: Request) -> AuditStartResponse:
        base_url = (settings.public_base_url or str(request.base_url)).rstrip("/")
        job = orch.create_and_start_job(request=payload, base_url=base_url)
        return AuditStartResponse(
            job_id=job.job_id,
            stream_url=f"{base_url}/api/audit/{job.job_id}/stream",
            status=job.status,
        )

    @app.get("/api/audit/{job_id}/stream")
    async def stream_audit(
        job_id: str,
        request: Request,
        url: str | None = Query(default=None),
    ) -> StreamingResponse:
        job = orch.get_job(job_id)
        if job is None:
            if not url:
                raise HTTPException(status_code=404, detail="Audit job not found")
            base_url = (settings.public_base_url or str(request.base_url)).rstrip("/")
            try:
                audit_req = AuditRequest(url=url)
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=exc.errors()) from exc
            job = orch.create_and_start_job(
                request=audit_req,
                base_url=base_url,
                job_id=job_id,
            )

        async def event_generator():
            async for event in orch.stream_events(job_id):
                if await request.is_disconnected():
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/audit/{job_id}", response_model=AuditJobSummary)
    async def get_audit_job(job_id: str) -> AuditJobSummary:
        job = orch.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Audit job not found")
        return job.to_summary()

    @app.get("/api/audit/{job_id}/screenshot")
    async def get_audit_screenshot(job_id: str) -> FileResponse:
        job = orch.get_job(job_id)
        if job is None or not job.screenshot_path:
            raise HTTPException(status_code=404, detail="Screenshot not found")
        path = Path(job.screenshot_path)
        if not path.exists():
            raise HTTPException(status_code=404, detail="Screenshot file missing")
        return FileResponse(path, media_type="image/png")

    @app.post("/api/audit/{job_id}/github-pr", response_model=GitHubPRResponse)
    async def create_github_pr(
        job_id: str,
        payload: GitHubPRRequest,
    ) -> GitHubPRResponse:
        job = orch.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Audit job not found")
        if job.status not in ("completed", "failed"):
            raise HTTPException(status_code=409, detail="Audit is still running")
        try:
            pr = await orch.github_pr.create_pr_for_job(
                job=job.to_summary(),
                repo=payload.repo,
                base_branch=payload.base_branch,
                title=payload.title,
                target_path=payload.target_path,
            )
            job.pr_url = pr.pr_url
            return pr
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"GitHub PR failed: {exc}") from exc

    return app


app = create_app()
