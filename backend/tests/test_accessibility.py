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
