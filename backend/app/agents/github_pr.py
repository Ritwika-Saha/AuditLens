"""Bonus GitHub PR integration: opens a pull request with AuditLens findings & Before -> After code fixes."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.models import AuditJobSummary, GitHubPRResponse


def format_audit_markdown(job: AuditJobSummary) -> str:
    """Render a clean Markdown fix report suitable for committing in a GitHub PR."""
    lines = [
        f"# AuditLens Automated Fix Report — `{job.url}`",
        "",
        f"- **Job ID:** `{job.job_id}`",
        f"- **Security Score:** **{job.security_score if job.security_score is not None else 'N/A'}/100**",
        f"- **Accessibility Score:** **{job.a11y_score if job.a11y_score is not None else 'N/A'}/100**",
        f"- **Total Issues Ranked:** {len(job.issues)}",
        "",
        "---",
        "",
    ]

    for idx, issue in enumerate(job.issues, start=1):
        lines.extend(
            [
                f"## {idx}. [{issue.severity.upper()}] {issue.title}",
                f"- **ID:** `{issue.id}`",
                f"- **Category:** `{issue.category}`",
                f"- **Target Element:** `{issue.element}`",
                "",
                issue.description,
                "",
                "**Before:**",
                "```",
                issue.before_code,
                "```",
                "",
                "**After (Recommended Fix):**",
                "```",
                issue.after_code,
                "```",
                "",
                "---",
                "",
            ]
        )

    return "\n".join(lines)


class GitHubPRService:
    """Creates a branch, commits the AuditLens patch report, and opens a GitHub Pull Request."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def create_pr_for_job(
        self,
        job: AuditJobSummary,
        repo: str,
        base_branch: str = "main",
        title: str | None = None,
        target_path: str = "auditlens-fixes/AUDIT_REPORT.md",
        token_override: str | None = None,
    ) -> GitHubPRResponse:
        token = (token_override or self.settings.github_token).strip()
        if not token:
            raise ValueError("GITHUB_TOKEN is not configured")
        if "/" not in repo:
            raise ValueError("repo must be in 'owner/repo' format")

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        api_base = f"https://api.github.com/repos/{repo}"
        branch_name = f"auditlens/fixes-{job.job_id}"
        markdown_content = format_audit_markdown(job)
        pr_title = title or f"chore(auditlens): security & accessibility fixes for {job.url}"

        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            # 1. Resolve base branch SHA
            ref_resp = await client.get(f"{api_base}/git/ref/heads/{base_branch}")
            ref_resp.raise_for_status()
            base_sha = ref_resp.json()["object"]["sha"]

            # 2. Create feature branch (ignore 422 if already exists and update)
            create_ref_resp = await client.post(
                f"{api_base}/git/refs",
                json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
            )
            if create_ref_resp.status_code not in (200, 201):
                create_ref_resp.raise_for_status()

            # 3. Check if target_path already exists on base branch to grab sha
            existing_sha: str | None = None
            existing_resp = await client.get(
                f"{api_base}/contents/{target_path}",
                params={"ref": branch_name},
            )
            if existing_resp.status_code == 200:
                existing_sha = existing_resp.json().get("sha")

            put_payload: dict[str, Any] = {
                "message": f"docs(auditlens): add ranked fixes for {job.url}",
                "content": base64.b64encode(markdown_content.encode("utf-8")).decode("ascii"),
                "branch": branch_name,
            }
            if existing_sha:
                put_payload["sha"] = existing_sha

            put_resp = await client.put(f"{api_base}/contents/{target_path}", json=put_payload)
            put_resp.raise_for_status()

            # 4. Open Pull Request
            critical_count = sum(1 for i in job.issues if i.severity == "critical")
            high_count = sum(1 for i in job.issues if i.severity == "high")
            pr_body = (
                f"## AuditLens Automated Security & Accessibility Report\n\n"
                f"- **Audited URL:** {job.url}\n"
                f"- **Security Score:** {job.security_score}/100\n"
                f"- **Accessibility Score:** {job.a11y_score}/100\n"
                f"- **Findings:** {len(job.issues)} total ({critical_count} critical, {high_count} high)\n\n"
                f"See `{target_path}` for full Before -> After code patches."
            )
            pr_resp = await client.post(
                f"{api_base}/pulls",
                json={
                    "title": pr_title,
                    "head": branch_name,
                    "base": base_branch,
                    "body": pr_body,
                },
            )
            pr_resp.raise_for_status()
            pr_data = pr_resp.json()

        return GitHubPRResponse(
            pr_url=pr_data["html_url"],
            pr_number=pr_data["number"],
            branch_name=branch_name,
            files_committed=[target_path],
        )
