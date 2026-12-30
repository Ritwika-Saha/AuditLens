"""Accessibility Agent: combines axe-core violations, DOM heuristics, and Vision LLM UI inspection."""

from __future__ import annotations

import logging
from pathlib import Path
import re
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


def _inject_attr(snippet: str, attr: str) -> str | None:
    """Insert an HTML attribute into the first opening tag of `snippet`, if present."""
    match = re.match(r"^(\s*<[a-zA-Z][a-zA-Z0-9:-]*\b)([^>]*)(/?>)", snippet, re.DOTALL)
    if not match:
        return None
    prefix, existing_attrs, closing = match.groups()
    rest = snippet[match.end() :]
    if existing_attrs and not existing_attrs.endswith((" ", "\n", "\t")):
        sep = " "
    elif not existing_attrs:
        sep = " "
    else:
        sep = ""
    return f"{prefix}{existing_attrs}{sep}{attr}{closing}{rest}"


def _build_axe_before_after(
    rule_id: str,
    html_snippet: str,
    help_text: str,
    failure_summary: str = "",
) -> tuple[str, str]:
    snippet = html_snippet.strip() or f"<!-- Violation for rule: {rule_id} -->"

    if rule_id in ("image-alt", "input-image-alt", "area-alt"):
        after = _inject_attr(snippet, 'alt="Describe the purpose of this image"')
        if not after:
            after = '<img src="..." alt="Descriptive alternative text" />'
        return snippet, after

    if rule_id in ("html-has-lang", "html-lang-valid"):
        if re.search(r'\blang\s*=\s*["\'][^"\']*["\']', snippet):
            return snippet, re.sub(r'\blang\s*=\s*["\'][^"\']*["\']', 'lang="en"', snippet, count=1)
        return "<html>", '<html lang="en">'

    if rule_id == "document-title":
        return "<head>\n  <!-- Missing <title> -->\n</head>", "<head>\n  <title>Descriptive Page Title</title>\n</head>"

    if rule_id in ("color-contrast", "color-contrast-enhanced"):
        return (
            f"/* Low contrast element (< 4.5:1 WCAG AA) */\n{snippet}",
            "/* Ensure >= 4.5:1 contrast for normal text (>= 3:1 for large text) */\n"
            "color: #0f172a;\nbackground-color: #f8fafc;",
        )

    if rule_id in ("button-name", "link-name"):
        attr = 'aria-label="Descriptive action"' if rule_id == "button-name" else 'aria-label="Descriptive destination"'
        if re.search(r'\baria-label\s*=\s*["\']\s*["\']', snippet):
            return snippet, re.sub(r'\baria-label\s*=\s*["\']\s*["\']', attr, snippet, count=1)
        if not re.search(r'\baria-label\s*=', snippet):
            injected = _inject_attr(snippet, attr)
            if injected:
                return snippet, injected
        tag = "button" if rule_id == "button-name" else 'a href="..."'
        close_tag = "button" if rule_id == "button-name" else "a"
        return snippet, f"<{tag} {attr}>Descriptive label</{close_tag}>"

    if rule_id in ("label", "select-name", "input-button-name"):
        if not re.search(r'\baria-label\s*=\s*["\'][^"\']+["\']', snippet):
            id_match = re.search(r'\bid\s*=\s*["\']([^"\']+)["\']', snippet)
            if id_match:
                field_id = id_match.group(1)
                return snippet, f'<label for="{field_id}">Field label</label>\n{snippet}'
            injected = _inject_attr(snippet, 'id="field-id"') or snippet
            return snippet, '<label for="field-id">Field label</label>\n' + injected
        return snippet, snippet

    if rule_id == "landmark-one-main":
        return (
            snippet,
            "<body>\n"
            "  <header><!-- Site navigation --></header>\n"
            "  <main id=\"main-content\">\n"
            "    <!-- Move primary page content inside <main> -->\n"
            "  </main>\n"
            "  <footer><!-- Site footer --></footer>\n"
            "</body>",
        )

    if rule_id == "region":
        return (
            snippet,
            "<main id=\"main-content\">\n"
            f"  <section aria-label=\"Content section\">\n    {snippet}\n  </section>\n"
            "</main>",
        )

    if rule_id == "aria-dialog-name":
        if "aria-label" not in snippet and "aria-labelledby" not in snippet:
            injected = _inject_attr(snippet, 'aria-labelledby="dialog-title"')
            if injected:
                return (
                    snippet,
                    f"{injected}\n  <!-- Ensure the dialog contains a matching heading: -->\n"
                    '  <h2 id="dialog-title">Dialog Title</h2>',
                )
        return (
            snippet,
            '<div role="dialog" aria-modal="true" aria-labelledby="dialog-title">\n'
            '  <h2 id="dialog-title">Dialog Title</h2>\n'
            "  <!-- Dialog content -->\n"
            "</div>",
        )

    if rule_id == "label-content-name-mismatch":
        soup = BeautifulSoup(snippet, "html.parser")
        el = soup.find()
        visible_text = el.get_text(" ", strip=True) if el else ""
        if el is not None and el.has_attr("aria-label") and visible_text:
            el["aria-label"] = visible_text
            return snippet, str(el)
        if visible_text:
            return (
                snippet,
                f"/* Remove mismatched aria-label or ensure it starts with the visible text \"{visible_text}\" */\n"
                f"<button>{visible_text}</button>",
            )
        return (
            snippet,
            "<!-- Ensure aria-label starts with or matches the visible button/link text -->\n"
            '<button aria-label="Submit form">Submit</button>',
        )

    if rule_id == "page-has-heading-one":
        return (
            snippet,
            "<main>\n  <h1>Primary Page Heading</h1>\n  <!-- Remaining page content -->\n</main>",
        )

    if rule_id == "heading-order":
        heading_match = re.match(r"^(\s*<)h([2-6])\b", snippet, re.IGNORECASE)
        if heading_match:
            level = int(heading_match.group(2))
            fixed_level = max(1, level - 1)
            after = re.sub(rf"<(/?)h{level}\b", rf"<\1h{fixed_level}", snippet, flags=re.IGNORECASE)
            return snippet, after
        return (
            snippet,
            "<h1>Page Title</h1>\n<h2>Section Heading</h2>\n<h3>Subsection Heading</h3>",
        )

    if rule_id == "bypass":
        return (
            snippet,
            '<a href="#main-content" class="skip-link">Skip to main content</a>\n'
            "<!-- Target landmark: -->\n"
            '<main id="main-content" tabindex="-1">...</main>',
        )

    if rule_id in ("frame-title", "frame-title-unique"):
        injected = _inject_attr(snippet, 'title="Embedded content description"')
        return snippet, injected or '<iframe src="..." title="Embedded content description"></iframe>'

    if rule_id == "meta-viewport":
        return snippet, '<meta name="viewport" content="width=device-width, initial-scale=1.0" />'

    if rule_id == "link-in-text-block":
        return (
            snippet,
            "/* Make inline links distinguishable without relying on color alone */\n"
            "a { text-decoration: underline; text-underline-offset: 2px; }",
        )

    if rule_id == "tabindex":
        after = re.sub(r'\btabindex\s*=\s*["\']?\d+["\']?', 'tabindex="0"', snippet, flags=re.IGNORECASE)
        return snippet, after if after != snippet else _inject_attr(snippet, 'tabindex="0"') or snippet

    if rule_id == "scrollable-region-focusable":
        injected = _inject_attr(snippet, 'tabindex="0" role="region" aria-label="Scrollable region"')
        return snippet, injected or '<div tabindex="0" role="region" aria-label="Scrollable region">...</div>'

    if rule_id in (
        "landmark-no-duplicate-banner",
        "landmark-no-duplicate-contentinfo",
        "landmark-no-duplicate-main",
        "landmark-unique",
    ):
        injected = _inject_attr(snippet, 'aria-label="Unique landmark label"')
        return (
            snippet,
            injected
            or "<!-- Keep only one top-level <header>/<main>/<footer> or distinguish landmarks with unique aria-label attributes -->",
        )

    if rule_id == "aria-hidden-focus":
        after = re.sub(r'\s*aria-hidden\s*=\s*["\']true["\']', "", snippet, flags=re.IGNORECASE)
        if after == snippet:
            after = _inject_attr(snippet, 'tabindex="-1"') or snippet
        return snippet, after

    if rule_id == "nested-interactive":
        return (
            snippet,
            "<!-- Move nested interactive controls into sibling elements instead of nesting <a>/<button> -->\n"
            "<div class=\"card\">\n"
            "  <a href=\"/details\">View details</a>\n"
            "  <button type=\"button\">Action</button>\n"
            "</div>",
        )

    if rule_id.startswith("duplicate-id"):
        after = re.sub(r'\bid\s*=\s*["\']([^"\']+)["\']', r'id="\1-unique"', snippet, count=1)
        return snippet, after

    summary_steps = [
        line.strip()
        for line in failure_summary.splitlines()
        if line.strip() and not line.strip().lower().startswith("fix ")
    ]
    action_note = "; ".join(summary_steps[:2]) if summary_steps else help_text
    return (
        snippet,
        f"/* Required remediation: {action_note} */\n"
        f"/* Target rule: {rule_id} — update the element attributes/structure below */\n"
        f"{snippet}",
    )


class AccessibilityAgent:
    """Finds WCAG violations and visual UI issues via axe-core + DOM checks + Vision LLM."""

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    async def analyze(
        self,
        crawl: CrawlResult,
        include_vision: bool = True,
        emit_status: Callable[[str], Awaitable[None] | None] | None = None,
        llm: LLMClient | None = None,
    ) -> list[RawFinding]:
        active_llm = llm or self.llm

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
            if active_llm.is_available:
                await _notify(
                    f"Running Vision LLM ({active_llm.provider}) inspection on captured screenshot for visual contrast & broken UI..."
                )
                vision_findings = await self._inspect_screenshot_with_vision(
                    crawl.primary_screenshot_path,
                    crawl.pages[0].final_url,
                    llm=active_llm,
                )
                llm_err = getattr(active_llm, "last_error", None)
                if llm_err:
                    await _notify(
                        f"Vision LLM skipped ({llm_err}); continuing with axe-core + DOM checks."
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

            before_code, after_code = _build_axe_before_after(
                rule_id, html_snippet, help_text, failure_summary
            )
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
        llm: LLMClient | None = None,
    ) -> list[RawFinding]:
        active_llm = llm or self.llm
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

        result = await active_llm.generate_json(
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
