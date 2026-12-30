"""Unit tests for the Accessibility Agent (axe-core mapping, DOM checks, and Vision LLM)."""

from pathlib import Path
import pytest

from app.agents.accessibility import AccessibilityAgent
from app.models import CrawlResult, CrawledPage


class FakeVisionLLM:
    provider = "gemini"
    is_available = True

    async def generate_json(self, **kwargs):
        return {
            "issues": [
                {
                    "severity": "medium",
                    "title": "Hero CTA text overlaps background illustration",
                    "description": "The primary button label clips on narrow hero container.",
                    "element": "section.hero > button.cta",
                    "before_code": "<button class='cta'>Get Started Now</button>",
                    "after_code": "<button class='cta whitespace-nowrap px-5 py-2.5'>Get Started Now</button>",
                }
            ]
        }


@pytest.mark.asyncio
async def test_accessibility_agent_maps_axe_dom_and_vision(tmp_path: Path) -> None:
    shot = tmp_path / "page_1.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    page = CrawledPage(
        url="https://example.test",
        final_url="https://example.test",
        html=(
            "<html><body>"
            "<img src='/logo.png'>"
            "<input type='email' name='email'>"
            "<button></button>"
            "</body></html>"
        ),
        screenshot_path=str(shot),
        axe_results={
            "violations": [
                {
                    "id": "color-contrast",
                    "impact": "serious",
                    "help": "Elements must meet minimum color contrast ratio thresholds",
                    "description": "Ensures contrast between foreground and background colors meets WCAG 2 AA.",
                    "helpUrl": "https://dequeuniversity.com/rules/axe/4.10/color-contrast",
                    "nodes": [
                        {
                            "html": '<button class="text-slate-400 bg-slate-200">Learn more</button>',
                            "target": ["button.text-slate-400"],
                            "failureSummary": "Element has insufficient color contrast of 2.9:1",
                        }
                    ],
                }
            ]
        },
    )
    crawl = CrawlResult(
        target_url=page.url,
        pages=[page],
        primary_screenshot_path=str(shot),
    )

    agent = AccessibilityAgent(llm=FakeVisionLLM())  # type: ignore[arg-type]
    findings = await agent.analyze(crawl, include_vision=True)
    rule_ids = {f.rule_id for f in findings}

    assert "a11y-color-contrast" in rule_ids
    assert "a11y-html-has-lang" in rule_ids
    assert "a11y-image-alt" in rule_ids
    assert "a11y-label" in rule_ids
    assert "a11y-button-name" in rule_ids
    assert "a11y-vision-1" in rule_ids


@pytest.mark.asyncio
async def test_accessibility_agent_produces_actionable_fixes() -> None:
    page = CrawledPage(
        url="https://example.test",
        final_url="https://example.test",
        html="<html lang='en'><body><div>No main</div></body></html>",
        axe_results={
            "violations": [
                {
                    "id": "landmark-one-main",
                    "impact": "moderate",
                    "help": "Document should have one main landmark",
                    "description": "Ensures the document has a main landmark.",
                    "nodes": [{"html": "<html lang=\"en\">", "target": ["html"]}],
                },
                {
                    "id": "aria-dialog-name",
                    "impact": "serious",
                    "help": "ARIA dialog and alertdialog nodes should have an accessible name",
                    "description": "Ensures every ARIA dialog has an accessible name.",
                    "nodes": [{"html": '<div role="dialog" class="modal"></div>', "target": [".modal"]}],
                },
                {
                    "id": "label-content-name-mismatch",
                    "impact": "serious",
                    "help": "Elements must have their visible text as part of their accessible name",
                    "description": "Ensures visible text is included in accessible name.",
                    "nodes": [
                        {
                            "html": '<button aria-label="Close panel">Dismiss</button>',
                            "target": ["button"],
                        }
                    ],
                },
            ]
        },
    )
    crawl = CrawlResult(target_url=page.url, pages=[page])
    findings = await AccessibilityAgent(llm=None).analyze(crawl, include_vision=False)
    by_rule = {f.rule_id: f for f in findings}

    assert "<main" in by_rule["a11y-landmark-one-main"].after_code
    assert not by_rule["a11y-landmark-one-main"].after_code.strip().startswith("<!-- Fix:")

    dialog_after = by_rule["a11y-aria-dialog-name"].after_code
    assert "aria-labelledby" in dialog_after or "aria-label" in dialog_after

    mismatch_after = by_rule["a11y-label-content-name-mismatch"].after_code
    assert 'aria-label="Dismiss"' in mismatch_after
