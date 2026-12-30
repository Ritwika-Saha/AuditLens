"""Pydantic data models for AuditLens API, SSE events, and agent artifacts."""

from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import re
from typing import Any, Literal
from urllib.parse import urlparse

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
    """Final event emitted when an audit completes or fails."""

    type: Literal["done"] = "done"
    status: Literal["completed", "failed"] = "completed"
    error: str | None = None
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


_DOMAIN_LABEL_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
_TLD_RE = re.compile(r"^(?:[a-zA-Z]{2,63}|xn--[a-zA-Z0-9-]{2,59})$")


def _is_valid_hostname(hostname: str) -> bool:
    """Validate that a hostname is localhost, an IP address, or a multi-label domain."""
    if not hostname or len(hostname) > 253:
        return False
    host = hostname.rstrip(".")
    if not host:
        return False
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass

    if "." not in host:
        return False
    labels = host.split(".")
    if any(not _DOMAIN_LABEL_RE.match(label) for label in labels):
        return False
    return bool(_TLD_RE.match(labels[-1]))


class AuditRequest(BaseModel):
    """Payload for starting a new URL audit."""

    url: str
    max_pages: int = Field(default=3, ge=1, le=10)
    include_vision: bool = True
    github_repo: str | None = Field(
        default=None,
        description="Optional GitHub repo in 'owner/repo' format to auto-open a fix PR.",
    )
    gemini_api_key: str | None = Field(
        default=None,
        description="Optional per-request Gemini API key (transient, never persisted or returned).",
    )
    openai_api_key: str | None = Field(
        default=None,
        description="Optional per-request OpenAI API key (transient, never persisted or returned).",
    )

    @field_validator("gemini_api_key", "openai_api_key")
    @classmethod
    def clean_api_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("URL is required")
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("URL must not contain whitespace")

        if "://" in cleaned:
            scheme = cleaned.split("://", 1)[0].lower()
            if scheme not in ("http", "https"):
                raise ValueError("URL scheme must be http or https")
        else:
            # Reject non-HTTP pseudo-schemes like javascript:, data:, mailto:, ftp:
            # while still allowing host:port inputs such as localhost:3000 or example.com:8080.
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+-]*:(?!\d+(?:/|$))", cleaned):
                raise ValueError("URL must use http:// or https://")
            cleaned = f"https://{cleaned}"

        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Enter a valid http:// or https:// URL")

        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("URL contains an invalid port") from exc
        if port is not None and not (1 <= port <= 65535):
            raise ValueError("URL port must be between 1 and 65535")

        hostname = parsed.hostname or ""
        if not _is_valid_hostname(hostname):
            raise ValueError(
                "Enter a valid domain name (e.g. https://example.com) or localhost/IP address"
            )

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
