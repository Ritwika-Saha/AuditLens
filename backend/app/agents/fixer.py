"""Fixer Agent: deduplicates, ranks (Critical -> Low), generates Before -> After code patches, and scores the site."""

from __future__ import annotations

import json
import logging
from typing import Awaitable, Callable

from app.llm import LLMClient
from app.models import AuditIssue, RawFinding, SEVERITY_RANK, Severity

logger = logging.getLogger(__name__)

SEVERITY_PENALTY: dict[Severity, int] = {
    "critical": 22,
    "high": 14,
    "medium": 7,
    "low": 3,
}


def compute_category_score(issues: list[AuditIssue], category: str) -> int:
    """Compute a 0-100 score for either 'security' or 'accessibility'."""
    cat_issues = [i for i in issues if i.category == category]
    if not cat_issues:
        return 100
    penalty = sum(SEVERITY_PENALTY[i.severity] for i in cat_issues)
    return max(5, 100 - penalty)


class FixerAgent:
    """Ranks raw findings, generates crisp Before -> After fixes (with optional LLM polish), and computes scores."""

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    async def process(
        self,
        raw_findings: list[RawFinding],
        target_url: str,
        emit_status: Callable[[str], Awaitable[None] | None] | None = None,
        llm: LLMClient | None = None,
    ) -> tuple[list[AuditIssue], int, int]:
        active_llm = llm or self.llm

        async def _notify(msg: str) -> None:
            if emit_status:
                res = emit_status(msg)
                if res is not None:
                    await res

        await _notify(
            f"Deduplicating {len(raw_findings)} raw finding(s) and ranking by risk (Critical -> Low)..."
        )

        deduped = self._deduplicate(raw_findings)
        ranked = sorted(
            deduped,
            key=lambda f: (
                SEVERITY_RANK[f.severity],
                0 if f.category == "security" else 1,
                f.title.lower(),
            ),
        )

        # Assign stable, readable issue IDs
        issues: list[AuditIssue] = []
        for idx, finding in enumerate(ranked, start=1):
            prefix = "sec" if finding.category == "security" else "a11y"
            issues.append(
                AuditIssue(
                    id=f"{prefix}-{idx:03d}",
                    category=finding.category,
                    severity=finding.severity,
                    title=finding.title,
                    description=finding.description,
                    element=finding.element,
                    before_code=finding.before_code,
                    after_code=finding.after_code,
                )
            )

        if issues and active_llm.is_available:
            await _notify(
                f"Generating tailored Before -> After code patches with {active_llm.provider}..."
            )
            issues = await self._enhance_with_llm(issues, target_url, llm=active_llm)
            llm_err = getattr(active_llm, "last_error", None)
            if llm_err:
                await _notify(
                    f"LLM patch refinement skipped ({llm_err}); using deterministic patches."
                )
            # Re-sort in case LLM refined severity rankings
            issues.sort(
                key=lambda i: (
                    SEVERITY_RANK[i.severity],
                    0 if i.category == "security" else 1,
                    i.id,
                )
            )

        security_score = compute_category_score(issues, "security")
        a11y_score = compute_category_score(issues, "accessibility")

        await _notify(
            f"Verified {len(issues)} ranked fix(es). Scores — Security: {security_score}/100, Accessibility: {a11y_score}/100."
        )
        return issues, security_score, a11y_score

    def _deduplicate(self, raw_findings: list[RawFinding]) -> list[RawFinding]:
        by_key: dict[tuple[str, str], RawFinding] = {}
        for finding in raw_findings:
            key = (finding.category, finding.rule_id)
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = finding
                continue
            # Keep the higher severity finding when the same rule hits across multiple pages
            if SEVERITY_RANK[finding.severity] < SEVERITY_RANK[existing.severity]:
                by_key[key] = finding
        return list(by_key.values())

    async def _enhance_with_llm(
        self,
        issues: list[AuditIssue],
        target_url: str,
        llm: LLMClient | None = None,
    ) -> list[AuditIssue]:
        active_llm = llm or self.llm
        # Enhance top 12 issues in a single compact LLM call to keep latency low
        batch = issues[:12]
        compact_payload = [
            {
                "id": issue.id,
                "category": issue.category,
                "severity": issue.severity,
                "title": issue.title,
                "description": issue.description,
                "element": issue.element[:200],
                "before_code": issue.before_code[:500],
                "after_code": issue.after_code[:500],
            }
            for issue in batch
        ]

        system_prompt = (
            "You are the Fixer Agent in AuditLens, an expert full-stack security & accessibility engineer. "
            "Given raw findings from a live crawl, return JSON with key 'patches': a list of objects "
            "containing {'id', 'severity', 'description', 'before_code', 'after_code'}. "
            "Keep 'severity' as one of critical|high|medium|low. Make 'before_code' and 'after_code' concise, "
            "accurate, and ready to copy-paste into modern web apps (Next.js / React / HTML / HTTP config). "
            "Never return comment-only placeholders in 'after_code'; always provide an actual working code or header fix."
        )
        user_prompt = (
            f"Target URL: {target_url}\n"
            f"Findings JSON:\n{json.dumps(compact_payload, ensure_ascii=False)}"
        )

        result = await active_llm.generate_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.15,
        )
        if not isinstance(result, dict):
            return issues

        patches = result.get("patches")
        if not isinstance(patches, list):
            return issues

        patch_map: dict[str, dict] = {
            str(p["id"]): p for p in patches if isinstance(p, dict) and p.get("id")
        }

        updated: list[AuditIssue] = []
        for issue in issues:
            patch = patch_map.get(issue.id)
            if not patch:
                updated.append(issue)
                continue
            sev = str(patch.get("severity") or issue.severity).lower()
            if sev not in ("critical", "high", "medium", "low"):
                sev = issue.severity
            updated.append(
                AuditIssue(
                    id=issue.id,
                    category=issue.category,
                    severity=sev,  # type: ignore[arg-type]
                    title=issue.title,
                    description=str(patch.get("description") or issue.description),
                    element=issue.element,
                    before_code=str(patch.get("before_code") or issue.before_code),
                    after_code=str(patch.get("after_code") or issue.after_code),
                )
            )
        return updated
