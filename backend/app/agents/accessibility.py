"""Accessibility Agent: combines axe-core violations, DOM heuristics, and Vision LLM UI inspection."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from bs4 import BeautifulSoup

from app.llm import LLMClient
from app.models import CrawlResult, CrawledPage, RawFinding, Severity

logger = logging.getLogger(__name__)

AXE_IMPACT_TO_SEVERITY: dict[str, Severity] = {
    "critical": "critical",
    "serious": "high",
    "moderate": "medium",
    "minor": "low",
}


def _build_axe_before_after(rule_id: str, html_snippet: str, help_text: str) -> tuple[str, str]:
    snippet = html_snippet.strip() or f"<!-- Violation for rule: {rule_id} -->"

    if rule_id == "image-alt":
        after = snippet.replace("<img", '<img alt="Describe the purpose of this image"', 1)
        if after == snippet:
            after = '<img src="..." alt="Descriptive alternative text" />'
        return snippet, after

    if rule_id == "html-has-lang":
        return "<html>", '<html lang="en">'

    if rule_id == "document-title":
        return "<head>\n  <!-- Missing <title> -->\n</head>", "<head>\n  <title>Descriptive Page Title</title>\n</head>"

    if rule_id == "color-contrast":
        return (
            f"/* Low contrast element (< 4.5:1 WCAG AA) */\n{snippet}",
            f"/* Ensure >= 4.5:1 contrast for normal text (>= 3:1 for large text) */\n"
            f"/* Example Tailwind/CSS fix: use darker foreground or lighter background */\n"
            f"color: #0f172a;\nbackground-color: #f8fafc;",
        )

    if rule_id in ("button-name", "link-name"):
        if "<button" in snippet and "aria-label" not in snippet:
            after = snippet.replace("<button", '<button aria-label="Descriptive action"', 1)
        elif "<a" in snippet and "aria-label" not in snippet:
            after = snippet.replace("<a", '<a aria-label="Descriptive destination"', 1)
        else:
            after = f"<!-- Add visible text or aria-label -->\n{snippet}"
        return snippet, after

    if rule_id == "label":
        if "aria-label" not in snippet:
            after = (
                '<label htmlFor="field-id" className="sr-only">Field label</label>\n'
                + snippet.replace("<input", '<input id="field-id"', 1)
            )
        else:
            after = snippet
        return snippet, after

    return snippet, f"<!-- Fix: {help_text} -->\n{snippet}"


class AccessibilityAgent:
    """Finds WCAG violations and visual UI issues via axe-core + DOM checks + Vision LLM."""

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    async def analyze(
        self,
        crawl: CrawlResult,
        include_vision: bool = True,
        emit_status: Callable[[str], Awaitable[None] | None] | None = None,
    ) -> list[RawFinding]:
        async def _notify(msg: str) -> None:
            if emit_status:
                res = emit_status(msg)
                if res is not None:
                    await res

        findings: list[RawFinding] = []
        if not crawl.pages:
            return findings

        await _notify("Running axe-core WCAG 2.1 AA rules and DOM accessibility audit...")

        for page in crawl.pages:
            page_axe_findings = self._map_axe_results(page)
            findings.extend(page_axe_findings)
            # Run lightweight DOM heuristics for rules not already caught by axe-core
            caught_rules = {f.rule_id for f in page_axe_findings}
            findings.extend(self._check_dom_heuristics(page, caught_rules))

        if include_vision and crawl.primary_screenshot_path:
            if self.llm.is_available:
                await _notify(
                    f"Running Vision LLM ({self.llm.provider}) inspection on captured screenshot for visual contrast & broken UI..."
                )
                vision_findings = await self._inspect_screenshot_with_vision(
                    crawl.primary_screenshot_path,
                    crawl.pages[0].final_url,
                )
                findings.extend(vision_findings)
            else:
                await _notify(
                    "Vision LLM skipped (no GEMINI_API_KEY / OPENAI_API_KEY configured); using axe-core + DOM checks."
                )

        await _notify(f"Accessibility Agent detected {len(findings)} raw accessibility signal(s).")
        return findings

    def _map_axe_results(self, page: CrawledPage) -> list[RawFinding]:
        findings: list[RawFinding] = []
        if not page.axe_results:
            return findings

        violations = page.axe_results.get("violations") or []
        for v in violations:
            rule_id = str(v.get("id") or "axe-unknown")
            impact = str(v.get("impact") or "moderate").lower()
            severity: Severity = AXE_IMPACT_TO_SEVERITY.get(impact, "medium")
            help_text = str(v.get("help") or rule_id)
            description = str(v.get("description") or help_text)
            help_url = str(v.get("helpUrl") or "")
            nodes = v.get("nodes") or []

            sample_node = nodes[0] if nodes else {}
            html_snippet = str(sample_node.get("html") or "")[:350]
            targets = sample_node.get("target") or []
            target_selector = ", ".join(str(t) for t in targets) if targets else rule_id
            failure_summary = str(sample_node.get("failureSummary") or "").strip()

            before_code, after_code = _build_axe_before_after(rule_id, html_snippet, help_text)
            count_note = f" ({len(nodes)} element(s) affected)" if len(nodes) > 1 else ""
            full_desc = f"{description}{count_note}."
            if failure_summary:
                full_desc += f" {failure_summary}"
            if help_url:
                full_desc += f" Reference: {help_url}"

            findings.append(
                RawFinding(
                    rule_id=f"a11y-{rule_id}",
                    category="accessibility",
                    severity=severity,
                    title=help_text,
                    description=full_desc,
                    element=html_snippet or target_selector,
                    before_code=before_code,
                    after_code=after_code,
                    page_url=page.final_url,
                    source="axe-core",
                )
            )

        return findings

    def _check_dom_heuristics(self, page: CrawledPage, caught_rules: set[str]) -> list[RawFinding]:
        findings: list[RawFinding] = []
        if not page.html:
            return findings

        soup = BeautifulSoup(page.html, "html.parser")

        # 1) Missing <html lang>
        if "a11y-html-has-lang" not in caught_rules:
            html_tag = soup.find("html")
            if html_tag is not None and not str(html_tag.get("lang") or "").strip():
                findings.append(
                    RawFinding(
                        rule_id="a11y-html-has-lang",
                        category="accessibility",
                        severity="medium",
                        title="<html> element missing a valid lang attribute",
                        description="Screen readers rely on the `lang` attribute on `<html>` to select the correct pronunciation profile.",
                        element="<html>",
                        before_code="<html>",
                        after_code='<html lang="en">',
                        page_url=page.final_url,
                        source="dom-a11y",
                    )
                )

        # 2) Images missing alt
        if "a11y-image-alt" not in caught_rules:
            missing_alt = [img for img in soup.find_all("img") if img.get("alt") is None]
            if missing_alt:
                sample = str(missing_alt[0])[:240]
                before, after = _build_axe_before_after("image-alt", sample, "Add alt text")
                findings.append(
                    RawFinding(
                        rule_id="a11y-image-alt",
                        category="accessibility",
                        severity="high",
                        title=f"{len(missing_alt)} image(s) missing alt attribute",
                        description=(
                            f"Found {len(missing_alt)} <img> element(s) without an `alt` attribute. "
                            "Informative images require descriptive alt text; decorative images should use `alt=\"\"`."
                        ),
                        element=sample,
                        before_code=before,
                        after_code=after,
                        page_url=page.final_url,
                        source="dom-a11y",
                    )
                )

        # 3) Form inputs missing labels
        if "a11y-label" not in caught_rules:
            label_fors = {
                str(lbl.get("for"))
                for lbl in soup.find_all("label")
                if lbl.get("for")
            }
            unlabeled_inputs = []
            for inp in soup.find_all(["input", "select", "textarea"]):
                inp_type = str(inp.get("type") or "").lower()
                if inp_type in ("hidden", "submit", "button", "reset", "image"):
                    continue
                has_aria = bool(inp.get("aria-label") or inp.get("aria-labelledby"))
                inp_id = str(inp.get("id") or "")
                wrapped_by_label = inp.find_parent("label") is not None
                if not has_aria and not wrapped_by_label and (not inp_id or inp_id not in label_fors):
                    unlabeled_inputs.append(inp)
            if unlabeled_inputs:
                sample = str(unlabeled_inputs[0])[:240]
                before, after = _build_axe_before_after("label", sample, "Associate form label")
                findings.append(
                    RawFinding(
                        rule_id="a11y-label",
                        category="accessibility",
                        severity="high",
                        title=f"{len(unlabeled_inputs)} form control(s) missing an accessible label",
                        description="Form fields without a `<label>`, `aria-label`, or `aria-labelledby` cannot be identified by assistive technologies.",
                        element=sample,
                        before_code=before,
                        after_code=after,
                        page_url=page.final_url,
                        source="dom-a11y",
                    )
                )

        # 4) Empty buttons / links
        if "a11y-button-name" not in caught_rules:
            empty_buttons = [
                btn
                for btn in soup.find_all("button")
                if not btn.get_text(strip=True)
                and not btn.get("aria-label")
                and not btn.get("aria-labelledby")
                and not btn.get("title")
            ]
            if empty_buttons:
                sample = str(empty_buttons[0])[:240]
                before, after = _build_axe_before_after("button-name", sample, "Add accessible button text")
                findings.append(
                    RawFinding(
                        rule_id="a11y-button-name",
                        category="accessibility",
                        severity="high",
                        title=f"{len(empty_buttons)} icon/empty button(s) lack an accessible name",
                        description="Buttons without visible text or `aria-label` are announced simply as 'button' to screen readers.",
                        element=sample,
                        before_code=before,
                        after_code=after,
                        page_url=page.final_url,
                        source="dom-a11y",
                    )
                )

        return findings

    async def _inspect_screenshot_with_vision(
        self,
        screenshot_path: str,
        page_url: str,
    ) -> list[RawFinding]:
        path = Path(screenshot_path)
        if not path.exists():
            return []

        image_bytes = path.read_bytes()
        system_prompt = (
            "You are a senior UI & WCAG accessibility auditor. Inspect the provided webpage screenshot "
            "for visual accessibility or broken UI issues that automated DOM scanners miss: "
            "low-contrast text over backgrounds/images, overlapping or clipped elements, broken layout, "
            "truncated interactive controls, or illegible typography. "
            "Return strict JSON: {\"issues\": [{\"severity\": \"high|medium|low\", \"title\": \"...\", "
            "\"description\": \"...\", \"element\": \"...\", \"before_code\": \"...\", \"after_code\": \"...\"}]}. "
            "Return at most 3 high-confidence issues; return {\"issues\": []} if the UI looks visually sound."
        )
        user_prompt = f"Audit the visual UI and accessibility of this screenshot captured at {page_url}."

        result = await self.llm.generate_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            image_bytes=image_bytes,
            image_mime_type="image/png",
        )
        if not isinstance(result, dict):
            return []

        raw_issues = result.get("issues") or []
        findings: list[RawFinding] = []
        for idx, item in enumerate(raw_issues[:3], start=1):
            if not isinstance(item, dict) or not item.get("title"):
                continue
            sev = str(item.get("severity") or "medium").lower()
            if sev not in ("critical", "high", "medium", "low"):
                sev = "medium"
            findings.append(
                RawFinding(
                    rule_id=f"a11y-vision-{idx}",
                    category="accessibility",
                    severity=sev,  # type: ignore[arg-type]
                    title=str(item["title"])[:140],
                    description=str(item.get("description") or item["title"]),
                    element=str(item.get("element") or f"Visual viewport ({page_url})"),
                    before_code=str(item.get("before_code") or "/* Visual layout/contrast issue observed in screenshot */"),
                    after_code=str(item.get("after_code") or "/* Increase contrast >= 4.5:1 or fix container overflow/spacing */"),
                    page_url=page_url,
                    source="vision-llm",
                )
            )
        return findings
