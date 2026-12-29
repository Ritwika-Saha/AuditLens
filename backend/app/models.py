"""Pydantic data models for AuditLens API, SSE events, and agent artifacts."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

AgentRole = Literal["explorer", "a11y", "security", "fixer"]
Severity = Literal["critical", "high", "medium", "low"]
IssueCategory = Literal["security", "accessibility"]

SEVERITY_RANK: dict[Severity, int] = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class AuditIssue(BaseModel):
    """Public finding contract expected by the AuditLens Next.js frontend."""

    id: str
    category: IssueCategory
    severity: Severity
    title: str
    description: str
    element: str
    before_code: str
    after_code: str


class StatusEvent(BaseModel):
    """Live progress update emitted by an agent."""

    type: Literal["status"] = "status"
    agent: AgentRole
    message: str
    timestamp: str = Field(default_factory=utc_now_iso)


class IssueEvent(BaseModel):
    """Streamed audit finding emitted during/after Fixer ranking."""

    type: Literal["issue"] = "issue"
    data: AuditIssue


class DoneEvent(BaseModel):
    """Final event emitted when an audit completes."""

    type: Literal["done"] = "done"
    security_score: int = Field(ge=0, le=100)
    a11y_score: int = Field(ge=0, le=100)
    screenshot_url: str | None = None


class RawFinding(BaseModel):
    """Internal unranked finding produced by Security or Accessibility agents."""

    rule_id: str
    category: IssueCategory
    severity: Severity
    title: str
    description: str
    element: str
    before_code: str
    after_code: str
    page_url: str = ""
    source: str = ""
    confidence: float = 1.0


class JSAsset(BaseModel):
    """JavaScript snippet or external script captured by Explorer."""

    url: str
    inline: bool = False
    content: str = ""
    truncated: bool = False


class CrawledPage(BaseModel):
    """Captured state for a single page crawled by Explorer."""

    url: str
    final_url: str
    status_code: int | None = None
    title: str = ""
    html: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    set_cookie_headers: list[str] = Field(default_factory=list)
    cookies: list[dict[str, Any]] = Field(default_factory=list)
    js_assets: list[JSAsset] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    screenshot_path: str | None = None
    axe_results: dict[str, Any] | None = None
    load_error: str | None = None


class CrawlResult(BaseModel):
    """Aggregated crawl artifact produced by the Explorer Agent."""

    target_url: str
    pages: list[CrawledPage] = Field(default_factory=list)
    primary_screenshot_path: str | None = None
    total_js_files: int = 0
    errors: list[str] = Field(default_factory=list)


class AuditRequest(BaseModel):
    """Payload for starting a new URL audit."""

    url: str
    max_pages: int = Field(default=3, ge=1, le=10)
    include_vision: bool = True
    github_repo: str | None = Field(
        default=None,
        description="Optional GitHub repo in 'owner/repo' format to auto-open a fix PR.",
    )

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("URL is required")
        if not cleaned.startswith(("http://", "https://")):
            cleaned = f"https://{cleaned}"
        return cleaned


class AuditStartResponse(BaseModel):
    """Response returned by POST /api/audit."""

    job_id: str
    stream_url: str
    status: str = "queued"


class AuditJobSummary(BaseModel):
    """Full status & result representation for GET /api/audit/{job_id}."""

    job_id: str
    url: str
    status: Literal["queued", "running", "completed", "failed"]
    created_at: str
    completed_at: str | None = None
    security_score: int | None = None
    a11y_score: int | None = None
    screenshot_url: str | None = None
    pages_crawled: list[str] = Field(default_factory=list)
    issues: list[AuditIssue] = Field(default_factory=list)
    logs: list[StatusEvent] = Field(default_factory=list)
    pr_url: str | None = None
    error: str | None = None


class GitHubPRRequest(BaseModel):
    """Payload for opening a GitHub Pull Request from an existing audit job."""

    repo: str = Field(description="Target repository in 'owner/repo' format.")
    base_branch: str = "main"
    title: str | None = None
    target_path: str = "auditlens-fixes/AUDIT_REPORT.md"


class GitHubPRResponse(BaseModel):
    """Response returned after creating a GitHub PR."""

    pr_url: str
    pr_number: int
    branch_name: str
    files_committed: list[str]
