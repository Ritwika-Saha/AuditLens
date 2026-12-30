"""Audit job store and multi-agent SSE pipeline orchestrator."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from app.agents.accessibility import AccessibilityAgent
from app.agents.explorer import ExplorerAgent
from app.agents.fixer import FixerAgent
from app.agents.github_pr import GitHubPRService
from app.agents.security import SecurityAgent
from app.config import Settings, get_settings
from app.llm import LLMClient
from app.models import (
    AgentRole,
    AuditIssue,
    AuditJobSummary,
    AuditRequest,
    DoneEvent,
    IssueEvent,
    StatusEvent,
    utc_now_iso,
)

logger = logging.getLogger(__name__)


def _format_crawl_error(raw_err: str) -> str:
    """Turn raw Playwright navigation errors into clear, user-facing messages."""
    text = (raw_err or "").strip()
    if "ERR_NAME_NOT_RESOLVED" in text:
        return "Could not resolve domain name (ERR_NAME_NOT_RESOLVED). Check that the URL is spelled correctly and reachable."
    if "ERR_CONNECTION_REFUSED" in text:
        return "Connection refused by target host (ERR_CONNECTION_REFUSED). Verify the server is running and accepting connections."
    if "ERR_CONNECTION_TIMED_OUT" in text or "Timeout" in text:
        return "Target URL timed out before loading. Check that the site is responsive and try again."
    if "ERR_CERT_" in text or "ERR_SSL_" in text:
        return "TLS/SSL certificate error while connecting to the target URL."
    if "ERR_EMPTY_RESPONSE" in text or "ERR_CONNECTION_RESET" in text:
        return "Target server closed or reset the connection unexpectedly."
    first_line = text.splitlines()[0].strip() if text else ""
    return first_line or "Target URL could not be loaded."


@dataclass
class AuditJob:
    job_id: str
    request: AuditRequest
    base_url: str = ""
    status: str = "queued"
    created_at: str = field(default_factory=utc_now_iso)
    completed_at: str | None = None
    security_score: int | None = None
    a11y_score: int | None = None
    screenshot_path: str | None = None
    screenshot_url: str | None = None
    pages_crawled: list[str] = field(default_factory=list)
    issues: list[AuditIssue] = field(default_factory=list)
    logs: list[StatusEvent] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: list[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=list)
    pr_url: str | None = None
    error: str | None = None
    done: bool = False
    task: asyncio.Task[None] | None = None

    def to_summary(self) -> AuditJobSummary:
        return AuditJobSummary(
            job_id=self.job_id,
            url=self.request.url,
            status=self.status,  # type: ignore[arg-type]
            created_at=self.created_at,
            completed_at=self.completed_at,
            security_score=self.security_score,
            a11y_score=self.a11y_score,
            screenshot_url=self.screenshot_url,
            pages_crawled=self.pages_crawled,
            issues=self.issues,
            logs=self.logs,
            pr_url=self.pr_url,
            error=self.error,
        )


class AuditOrchestrator:
    """Manages audit jobs and streams live agent events over SSE."""

    def __init__(
        self,
        settings: Settings | None = None,
        explorer: ExplorerAgent | None = None,
        security: SecurityAgent | None = None,
        accessibility: AccessibilityAgent | None = None,
        fixer: FixerAgent | None = None,
        github_pr: GitHubPRService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        llm = LLMClient(self.settings)
        self.explorer = explorer or ExplorerAgent(self.settings)
        self.security = security or SecurityAgent()
        self.accessibility = accessibility or AccessibilityAgent(llm=llm)
        self.fixer = fixer or FixerAgent(llm=llm)
        self.github_pr = github_pr or GitHubPRService(self.settings)
        self._jobs: dict[str, AuditJob] = {}

    def get_job(self, job_id: str) -> AuditJob | None:
        return self._jobs.get(job_id)

    def create_and_start_job(
        self,
        request: AuditRequest,
        base_url: str = "",
        job_id: str | None = None,
    ) -> AuditJob:
        jid = job_id or f"audit-{uuid.uuid4().hex[:10]}"
        resolved_base = (self.settings.public_base_url or base_url).rstrip("/")
        job = AuditJob(job_id=jid, request=request, base_url=resolved_base)
        self._jobs[jid] = job
        job.task = asyncio.create_task(self._run_pipeline(job))
        return job

    async def _publish(self, job: AuditJob, payload: dict[str, Any]) -> None:
        job.events.append(payload)
        for q in list(job.subscribers):
            await q.put(payload)

    async def _emit_status(self, job: AuditJob, agent: AgentRole, message: str) -> None:
        evt = StatusEvent(agent=agent, message=message)
        job.logs.append(evt)
        await self._publish(job, evt.model_dump())

    async def _close_subscribers(self, job: AuditJob) -> None:
        job.done = True
        for q in list(job.subscribers):
            await q.put(None)

    def _resolve_job_llm(self, request: AuditRequest) -> LLMClient | None:
        if request.gemini_api_key:
            job_settings = self.settings.model_copy(
                update={
                    "llm_provider": "gemini",
                    "gemini_api_key": request.gemini_api_key,
                }
            )
            return LLMClient(job_settings)
        if request.openai_api_key:
            job_settings = self.settings.model_copy(
                update={
                    "llm_provider": "openai",
                    "openai_api_key": request.openai_api_key,
                }
            )
            return LLMClient(job_settings)
        return None

    async def _run_pipeline(self, job: AuditJob) -> None:
        job.status = "running"
        job_llm = self._resolve_job_llm(job.request)
        try:
            crawl = await self.explorer.crawl(
                job_id=job.job_id,
                target_url=job.request.url,
                max_pages=job.request.max_pages,
                emit_status=lambda msg: self._emit_status(job, "explorer", msg),
            )
            job.pages_crawled = [p.final_url for p in crawl.pages]
            job.screenshot_path = crawl.primary_screenshot_path
            if job.screenshot_path:
                prefix = job.base_url if job.base_url else ""
                job.screenshot_url = f"{prefix}/api/audit/{job.job_id}/screenshot"

            if not crawl.pages or all(p.load_error for p in crawl.pages):
                raw_err = crawl.errors[0] if crawl.errors else "Target URL could not be loaded."
                err_msg = _format_crawl_error(raw_err)
                job.error = err_msg
                job.status = "failed"
                await self._emit_status(job, "explorer", f"Crawl failed: {err_msg}")
                job.security_score = None
                job.a11y_score = None
                job.completed_at = utc_now_iso()
                await self._publish(
                    job,
                    DoneEvent(
                        status="failed",
                        error=err_msg,
                        security_score=0,
                        a11y_score=0,
                        screenshot_url=job.screenshot_url,
                    ).model_dump(),
                )
                return

            # Run Accessibility & Security agents concurrently
            a11y_kwargs: dict[str, Any] = {
                "crawl": crawl,
                "include_vision": job.request.include_vision,
                "emit_status": lambda msg: self._emit_status(job, "a11y", msg),
            }
            if job_llm is not None:
                a11y_kwargs["llm"] = job_llm

            a11y_task = asyncio.create_task(self.accessibility.analyze(**a11y_kwargs))
            sec_task = asyncio.create_task(
                self.security.analyze(
                    crawl=crawl,
                    emit_status=lambda msg: self._emit_status(job, "security", msg),
                )
            )
            a11y_findings, sec_findings = await asyncio.gather(a11y_task, sec_task)
            raw_findings = [*sec_findings, *a11y_findings]

            fixer_kwargs: dict[str, Any] = {
                "raw_findings": raw_findings,
                "target_url": job.request.url,
                "emit_status": lambda msg: self._emit_status(job, "fixer", msg),
            }
            if job_llm is not None:
                fixer_kwargs["llm"] = job_llm

            issues, security_score, a11y_score = await self.fixer.process(**fixer_kwargs)

            job.issues = issues
            job.security_score = security_score
            job.a11y_score = a11y_score

            # Stream ranked issues one by one
            for issue in issues:
                await self._publish(job, IssueEvent(data=issue).model_dump())

            # Optional bonus: auto-open GitHub PR if requested & configured
            if job.request.github_repo:
                if self.settings.github_token.strip():
                    await self._emit_status(
                        job,
                        "fixer",
                        f"Opening automated GitHub PR on {job.request.github_repo}...",
                    )
                    try:
                        pr = await self.github_pr.create_pr_for_job(
                            job=job.to_summary(),
                            repo=job.request.github_repo,
                        )
                        job.pr_url = pr.pr_url
                        await self._emit_status(
                            job,
                            "fixer",
                            f"Opened GitHub PR #{pr.pr_number}: {pr.pr_url}",
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("GitHub PR creation failed: %s", exc)
                        await self._emit_status(
                            job,
                            "fixer",
                            f"GitHub PR skipped ({exc}).",
                        )
                else:
                    await self._emit_status(
                        job,
                        "fixer",
                        "GitHub PR skipped (GITHUB_TOKEN not set).",
                    )

            job.status = "completed"
            job.completed_at = utc_now_iso()
            await self._emit_status(job, "fixer", "Audit complete.")
            await self._publish(
                job,
                DoneEvent(
                    security_score=security_score,
                    a11y_score=a11y_score,
                    screenshot_url=job.screenshot_url,
                ).model_dump(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Audit pipeline crashed for %s", job.job_id)
            job.status = "failed"
            job.error = str(exc)
            job.completed_at = utc_now_iso()
            await self._emit_status(job, "fixer", f"Audit encountered an unexpected error: {exc}")
            await self._publish(
                job,
                DoneEvent(
                    status="failed",
                    error=f"Audit encountered an unexpected error: {exc}",
                    security_score=job.security_score or 0,
                    a11y_score=job.a11y_score or 0,
                    screenshot_url=job.screenshot_url,
                ).model_dump(),
            )
        finally:
            # Scrub transient per-request API keys from memory once the job finishes
            job.request.gemini_api_key = None
            job.request.openai_api_key = None
            await self._close_subscribers(job)

    async def stream_events(self, job_id: str) -> AsyncIterator[dict[str, Any]]:
        """Yield buffered and live events for an audit job until completion."""
        job = self._jobs.get(job_id)
        if job is None:
            return

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        snapshot = list(job.events)
        already_done = job.done
        if not already_done:
            job.subscribers.append(queue)

        try:
            for item in snapshot:
                yield item

            if already_done:
                return

            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if queue in job.subscribers:
                job.subscribers.remove(queue)
