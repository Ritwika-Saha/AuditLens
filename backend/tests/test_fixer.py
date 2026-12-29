"""Unit tests for the Fixer Agent and GitHub PR markdown formatter."""

import pytest

from app.agents.fixer import FixerAgent
from app.agents.github_pr import format_audit_markdown
from app.models import AuditJobSummary, RawFinding


class DisabledLLM:
    provider = "none"
    is_available = False


class MockFixerLLM:
    provider = "openai"
    is_available = True

    async def generate_json(self, **kwargs):
        return {
            "patches": [
                {
                    "id": "sec-001",
                    "severity": "critical",
                    "description": "Tailored CSP description from GPT-4o.",
                    "before_code": "// before tailored",
                    "after_code": "// after tailored",
                }
            ]
        }


@pytest.mark.asyncio
async def test_fixer_ranks_deduplicates_and_scores() -> None:
    raw = [
        RawFinding(
            rule_id="sec-missing-referrer-policy",
            category="security",
            severity="low",
            title="Missing Referrer-Policy",
            description="Low risk header",
            element="HTTP Header",
            before_code="// missing",
            after_code="Referrer-Policy: strict-origin-when-cross-origin",
        ),
        RawFinding(
            rule_id="a11y-image-alt",
            category="accessibility",
            severity="high",
            title="Image missing alt",
            description="High a11y issue on page 1",
            element="<img src='/a.png'>",
            before_code="<img src='/a.png'>",
            after_code="<img src='/a.png' alt='Logo'>",
        ),
        RawFinding(
            rule_id="a11y-image-alt",
            category="accessibility",
            severity="medium",
            title="Image missing alt (dup)",
            description="Duplicate lower severity",
            element="<img src='/b.png'>",
            before_code="<img src='/b.png'>",
            after_code="<img src='/b.png' alt='Banner'>",
        ),
        RawFinding(
            rule_id="sec-missing-csp",
            category="security",
            severity="critical",
            title="Missing CSP",
            description="Critical header",
            element="HTTP Header",
            before_code="// missing",
            after_code="Content-Security-Policy: default-src 'self';",
        ),
    ]

    agent = FixerAgent(llm=DisabledLLM())  # type: ignore[arg-type]
    issues, sec_score, a11y_score = await agent.process(raw, "https://example.test")

    assert len(issues) == 3
    assert [i.severity for i in issues] == ["critical", "high", "low"]
    assert sec_score == 75
    assert a11y_score == 86


@pytest.mark.asyncio
async def test_fixer_llm_enhancement_and_pr_markdown() -> None:
    raw = [
        RawFinding(
            rule_id="sec-missing-csp",
            category="security",
            severity="critical",
            title="Missing CSP",
            description="Raw description",
            element="HTTP Header",
            before_code="// raw before",
            after_code="// raw after",
        )
    ]

    agent = FixerAgent(llm=MockFixerLLM())  # type: ignore[arg-type]
    issues, sec_score, a11y_score = await agent.process(raw, "https://example.test")

    assert issues[0].description == "Tailored CSP description from GPT-4o."
    assert issues[0].after_code == "// after tailored"

    summary = AuditJobSummary(
        job_id="audit-123",
        url="https://example.test",
        status="completed",
        created_at="2026-12-29T00:00:00Z",
        security_score=sec_score,
        a11y_score=a11y_score,
        issues=issues,
    )
    md = format_audit_markdown(summary)
    assert "# AuditLens Automated Fix Report" in md
    assert "// after tailored" in md
