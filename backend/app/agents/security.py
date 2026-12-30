"""Security Agent: audits HTTP security headers, cookies, mixed content, and JS secrets."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Awaitable, Callable
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.models import CrawlResult, CrawledPage, RawFinding, Severity


@dataclass(frozen=True)
class SecretPattern:
    rule_id: str
    name: str
    severity: Severity
    pattern: re.Pattern[str]
    env_hint: str
    description: str


SECRET_PATTERNS: list[SecretPattern] = [
    SecretPattern(
        rule_id="sec-secret-aws",
        name="Exposed AWS Access Key ID",
        severity="critical",
        pattern=re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
        env_hint="AWS_ACCESS_KEY_ID",
        description="An AWS Access Key ID was found in client-side JavaScript. Attackers can extract it from browser devtools and access AWS resources.",
    ),
    SecretPattern(
        rule_id="sec-secret-openai",
        name="Leaked OpenAI API Key in Frontend Bundle",
        severity="critical",
        pattern=re.compile(r"\b(sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,})\b"),
        env_hint="OPENAI_API_KEY",
        description="An OpenAI API key appears in frontend JavaScript. Anyone visiting the site can copy it and incur unauthorized API charges.",
    ),
    SecretPattern(
        rule_id="sec-secret-anthropic",
        name="Leaked Anthropic API Key in Frontend Bundle",
        severity="critical",
        pattern=re.compile(r"\b(sk-ant-api03-[A-Za-z0-9_-]{24,})\b"),
        env_hint="ANTHROPIC_API_KEY",
        description="An Anthropic API key was detected in client-side code. Move AI calls behind a server-side API route.",
    ),
    SecretPattern(
        rule_id="sec-secret-stripe",
        name="Leaked Stripe Live Secret Key",
        severity="critical",
        pattern=re.compile(r"\b((?:sk|rk)_live_[0-9a-zA-Z]{24,})\b"),
        env_hint="STRIPE_SECRET_KEY",
        description="A Stripe live secret or restricted key was exposed in client-side JS, risking full payment account compromise.",
    ),
    SecretPattern(
        rule_id="sec-secret-github",
        name="Leaked GitHub Personal Access Token",
        severity="critical",
        pattern=re.compile(r"\b((?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
        env_hint="GITHUB_TOKEN",
        description="A GitHub token was found in public frontend JS. Revoke the token immediately and move GitHub API calls server-side.",
    ),
    SecretPattern(
        rule_id="sec-secret-google",
        name="Hardcoded Google / Gemini API Key in Client JS",
        severity="high",
        pattern=re.compile(r"\b(AIza[0-9A-Za-z\-_]{35})\b"),
        env_hint="GEMINI_API_KEY",
        description="A Google API key (`AIza...`) is embedded in client-side code. If unrestricted or used for Gemini/Maps billing, it can be abused by third parties.",
    ),
    SecretPattern(
        rule_id="sec-secret-slack",
        name="Leaked Slack Token or Webhook URL",
        severity="high",
        pattern=re.compile(r"(xox[baprs]-[0-9A-Za-z-]{12,}|https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+)"),
        env_hint="SLACK_WEBHOOK_URL",
        description="A Slack credential or incoming webhook URL was found in client-side JS, allowing attackers to post or read workspace data.",
    ),
    SecretPattern(
        rule_id="sec-secret-private-key",
        name="Private Key Material Embedded in Frontend Code",
        severity="critical",
        pattern=re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----)"),
        env_hint="SIGNING_PRIVATE_KEY",
        description="A PEM private key header was found in frontend JavaScript. Private keys must never be shipped to browsers.",
    ),
    SecretPattern(
        rule_id="sec-secret-generic",
        name="Potential Hardcoded Secret / API Token in JS",
        severity="high",
        pattern=re.compile(
            r"""(?:client_secret|secret_key|private_key|auth_token|api_secret|bearer_token|database_url)\s*[:=]\s*["']([A-Za-z0-9_\-/:+=.@]{20,})["']""",
            re.IGNORECASE,
        ),
        env_hint="API_SECRET",
        description="A high-entropy secret literal is assigned directly in frontend JavaScript. Move sensitive credentials to server environment variables.",
    ),
]


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    freq = {ch: value.count(ch) / len(value) for ch in set(value)}
    return -sum(p * math.log2(p) for p in freq.values())


def _mask_secret(secret: str) -> str:
    if len(secret) <= 10:
        return f"{secret[:3]}***"
    return f"{secret[:6]}...{secret[-4:]}"


def _extract_line_snippet(content: str, start: int, end: int) -> str:
    line_start = content.rfind("\n", 0, start) + 1
    line_end = content.find("\n", end)
    if line_end == -1:
        line_end = len(content)
    snippet = content[line_start:line_end].strip()
    if len(snippet) > 180:
        rel_start = max(0, start - line_start - 40)
        snippet = snippet[rel_start : rel_start + 180]
    return snippet


class SecurityAgent:
    """Analyzes HTTP headers, cookies, mixed content, and JS bundles for vulnerabilities."""

    async def analyze(
        self,
        crawl: CrawlResult,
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

        await _notify(
            f"Inspecting HTTP security headers, cookies, and {crawl.total_js_files} JS assets across {len(crawl.pages)} page(s)..."
        )

        primary = crawl.pages[0]
        findings.extend(self._check_headers(primary))
        findings.extend(self._check_cookies(crawl.pages))

        for page in crawl.pages:
            findings.extend(self._check_dom_security(page))
            findings.extend(self._check_js_secrets(page))

        await _notify(f"Security Agent identified {len(findings)} raw security signal(s).")

        return findings

    def _check_headers(self, page: CrawledPage) -> list[RawFinding]:
        findings: list[RawFinding] = []
        headers = {k.lower(): v for k, v in page.headers.items()}
        host = urlparse(page.final_url).hostname or page.final_url
        is_https = page.final_url.startswith("https://")

        csp = headers.get("content-security-policy", "")
        if not csp:
            findings.append(
                RawFinding(
                    rule_id="sec-missing-csp",
                    category="security",
                    severity="critical",
                    title="Missing Content-Security-Policy (CSP) Header",
                    description=(
                        f"No Content-Security-Policy header was returned by {host}. "
                        "Without CSP, browsers cannot restrict inline scripts or untrusted script origins, increasing XSS impact."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code=(
                        "// Missing Content-Security-Policy response header\n"
                        "// next.config.ts (or reverse proxy)\n"
                        "const nextConfig = { reactStrictMode: true };"
                    ),
                    after_code=(
                        "Content-Security-Policy: default-src 'self'; script-src 'self'; "
                        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
                        "object-src 'none'; base-uri 'self'; frame-ancestors 'none';"
                    ),
                    page_url=page.final_url,
                    source="headers",
                )
            )
        elif "'unsafe-eval'" in csp or re.search(r"script-src[^;]*\*", csp):
            findings.append(
                RawFinding(
                    rule_id="sec-weak-csp",
                    category="security",
                    severity="high",
                    title="Permissive Content-Security-Policy Directive",
                    description=(
                        "The Content-Security-Policy allows `'unsafe-eval'` or wildcard `*` script sources, weakening XSS protection."
                    ),
                    element=f"Content-Security-Policy: {csp[:140]}",
                    before_code=f"Content-Security-Policy: {csp}",
                    after_code=(
                        "Content-Security-Policy: default-src 'self'; script-src 'self'; "
                        "object-src 'none'; base-uri 'self'; frame-ancestors 'none';"
                    ),
                    page_url=page.final_url,
                    source="headers",
                )
            )

        hsts = headers.get("strict-transport-security", "")
        if is_https and not hsts:
            findings.append(
                RawFinding(
                    rule_id="sec-missing-hsts",
                    category="security",
                    severity="high",
                    title="Missing Strict-Transport-Security (HSTS) Header",
                    description=(
                        "The HTTPS response omits Strict-Transport-Security, allowing potential SSL-stripping downgrade attacks on initial HTTP visits."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code="// Strict-Transport-Security header not present in response",
                    after_code="Strict-Transport-Security: max-age=31536000; includeSubDomains; preload",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        x_frame = headers.get("x-frame-options", "")
        has_frame_ancestors = "frame-ancestors" in csp.lower()
        if not x_frame and not has_frame_ancestors:
            findings.append(
                RawFinding(
                    rule_id="sec-missing-xfo",
                    category="security",
                    severity="medium",
                    title="Missing Clickjacking Protection (X-Frame-Options / frame-ancestors)",
                    description=(
                        "Neither X-Frame-Options nor CSP `frame-ancestors` is set, leaving the page embeddable in malicious iframes."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code="// X-Frame-Options header absent",
                    after_code="X-Frame-Options: DENY\nContent-Security-Policy: frame-ancestors 'none';",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        xcto = headers.get("x-content-type-options", "")
        if xcto.lower() != "nosniff":
            findings.append(
                RawFinding(
                    rule_id="sec-missing-xcto",
                    category="security",
                    severity="medium",
                    title="Missing X-Content-Type-Options: nosniff Header",
                    description=(
                        "Without `X-Content-Type-Options: nosniff`, browsers may MIME-sniff responses and execute disguised scripts."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code=f"X-Content-Type-Options: {xcto or '(missing)'}",
                    after_code="X-Content-Type-Options: nosniff",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        if "referrer-policy" not in headers:
            findings.append(
                RawFinding(
                    rule_id="sec-missing-referrer-policy",
                    category="security",
                    severity="low",
                    title="Missing Referrer-Policy Header",
                    description=(
                        "No Referrer-Policy header is set. Sensitive query parameters or paths could leak in Referer headers to external links."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code="// Referrer-Policy header absent",
                    after_code="Referrer-Policy: strict-origin-when-cross-origin",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        if "permissions-policy" not in headers:
            findings.append(
                RawFinding(
                    rule_id="sec-missing-permissions-policy",
                    category="security",
                    severity="low",
                    title="Missing Permissions-Policy Header",
                    description=(
                        "No Permissions-Policy header restricts powerful browser APIs like camera, microphone, or geolocation."
                    ),
                    element=f"HTTP Response Header ({host})",
                    before_code="// Permissions-Policy header absent",
                    after_code="Permissions-Policy: camera=(), microphone=(), geolocation=()",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        x_powered_by = headers.get("x-powered-by", "")
        if x_powered_by:
            findings.append(
                RawFinding(
                    rule_id="sec-info-x-powered-by",
                    category="security",
                    severity="low",
                    title="Server Technology Fingerprinting via X-Powered-By",
                    description=(
                        f"The response exposes `X-Powered-By: {x_powered_by}`, helping attackers target framework-specific vulnerabilities."
                    ),
                    element=f"X-Powered-By: {x_powered_by}",
                    before_code=f"X-Powered-By: {x_powered_by}",
                    after_code="// Disable in Express/Next.js:\napp.disable('x-powered-by');\n// Or in next.config.ts:\npoweredByHeader: false,",
                    page_url=page.final_url,
                    source="headers",
                )
            )

        return findings

    _CSRF_COOKIE_RE = re.compile(r"(?:csrf|xsrf)", re.I)
    _SENSITIVE_COOKIE_RE = re.compile(
        r"(?:sess|session|auth|token|jwt|sid|refresh|access|credential|passwd|secret|user_?id|account)",
        re.I,
    )
    _CLIENT_PREF_COOKIE_RE = re.compile(
        r"(?:^(?:theme|lang|language|locale|consent|cookieconsent|tz|timezone|mode|sidebar|currency|region)$|"
        r"^(?:_ga|_gid|_gat|welcomebanner|continuecode))",
        re.I,
    )

    def _classify_cookie(self, cookie_name: str) -> str:
        """Classify cookie purpose as 'csrf', 'sensitive', 'client_pref', or 'general'."""
        if self._CSRF_COOKIE_RE.search(cookie_name):
            return "csrf"
        if self._SENSITIVE_COOKIE_RE.search(cookie_name):
            return "sensitive"
        if self._CLIENT_PREF_COOKIE_RE.search(cookie_name):
            return "client_pref"
        return "general"

    def _build_cookie_finding(
        self,
        *,
        cookie_name: str,
        redacted_val: str,
        existing_attrs: list[str],
        has_httponly: bool,
        has_secure: bool,
        has_samesite: bool,
        samesite_none_insecure: bool,
        page_url: str,
    ) -> RawFinding | None:
        is_https = page_url.startswith("https://")
        purpose = self._classify_cookie(cookie_name)

        missing: list[str] = []
        if purpose == "sensitive" and not has_httponly:
            missing.append("HttpOnly")
        if is_https and not has_secure:
            missing.append("Secure")
        if not has_samesite or samesite_none_insecure:
            missing.append("SameSite=Lax" if samesite_none_insecure else "SameSite")

        if purpose == "general" and not has_httponly and not missing:
            # Only flag HttpOnly on general cookies as a low-severity verification item
            missing.append("HttpOnly (verify if JS access needed)")

        if not missing:
            return None

        recommended_attrs = list(existing_attrs)
        if purpose == "sensitive":
            desired = ("HttpOnly", "Secure", "SameSite=Lax")
        else:
            desired = ("Secure", "SameSite=Lax")

        for flag in desired:
            key = flag.split("=")[0].lower()
            if not any(a.lower().startswith(key) for a in recommended_attrs):
                recommended_attrs.append(flag)
            elif key == "samesite" and samesite_none_insecure:
                recommended_attrs = [
                    flag if a.lower().startswith("samesite") else a
                    for a in recommended_attrs
                ]

        before_str = f"Set-Cookie: {cookie_name}={redacted_val}" + (
            f"; {'; '.join(existing_attrs)}" if existing_attrs else ""
        )
        after_str = f"Set-Cookie: {cookie_name}={redacted_val}; " + "; ".join(recommended_attrs)

        if purpose == "sensitive":
            severity: Severity = "high" if (not has_httponly or (is_https and not has_secure)) else "medium"
            description = (
                f"Session/auth cookie `{cookie_name}` is missing security flags ({', '.join(missing)}), "
                "increasing exposure to XSS token theft, CSRF, or unencrypted interception."
            )
        elif purpose == "csrf":
            severity = "medium" if (is_https and not has_secure) else "low"
            description = (
                f"CSRF token cookie `{cookie_name}` is missing {', '.join(missing)}. "
                "Note: `HttpOnly` is intentionally omitted when frontend JavaScript reads this cookie for double-submit CSRF headers, "
                "but `Secure` and `SameSite` should still be set."
            )
        elif purpose == "client_pref":
            severity = "low"
            description = (
                f"Client preference/analytics cookie `{cookie_name}` is missing {', '.join(missing)}. "
                "JavaScript access is expected for non-sensitive UI/analytics state, so `HttpOnly` is not required; "
                "add `Secure` and `SameSite` to protect transport and cross-site behavior."
            )
        else:
            severity = "medium" if (is_https and not has_secure) else "low"
            extra_note = (
                " Verify whether JavaScript access to this cookie is intentional; if not, add `HttpOnly` as well."
                if not has_httponly
                else ""
            )
            description = (
                f"Cookie `{cookie_name}` is missing {', '.join(missing)}.{extra_note}"
            )
            if not has_httponly and "HttpOnly" not in " ".join(recommended_attrs):
                after_str += "\n// Add '; HttpOnly' if this cookie does not need to be read by client-side JavaScript"

        return RawFinding(
            rule_id=f"sec-cookie-{cookie_name.lower()}",
            category="security",
            severity=severity,
            title=f"Cookie '{cookie_name}' Missing {', '.join(missing)} Attribute(s)",
            description=description,
            element=before_str,
            before_code=before_str,
            after_code=after_str,
            page_url=page_url,
            source="cookies",
        )

    def _check_cookies(self, pages: list[CrawledPage]) -> list[RawFinding]:
        findings: list[RawFinding] = []
        seen_cookies: set[str] = set()

        for page in pages:
            # 1) Inspect raw Set-Cookie headers
            for raw_cookie in page.set_cookie_headers:
                parts = [p.strip() for p in raw_cookie.split(";") if p.strip()]
                if not parts or "=" not in parts[0]:
                    continue
                name, raw_val = parts[0].split("=", 1)
                cookie_name = name.strip()
                if cookie_name in seen_cookies:
                    continue
                seen_cookies.add(cookie_name)

                attrs_lower = {p.lower() for p in parts[1:]}
                has_httponly = "httponly" in attrs_lower
                has_secure = "secure" in attrs_lower
                samesite_vals = [a for a in attrs_lower if a.startswith("samesite=")]
                has_samesite = bool(samesite_vals)
                samesite_none_insecure = any(a == "samesite=none" for a in samesite_vals) and not has_secure
                redacted_val = _mask_secret(raw_val) if len(raw_val) > 12 else raw_val

                finding = self._build_cookie_finding(
                    cookie_name=cookie_name,
                    redacted_val=redacted_val,
                    existing_attrs=parts[1:],
                    has_httponly=has_httponly,
                    has_secure=has_secure,
                    has_samesite=has_samesite,
                    samesite_none_insecure=samesite_none_insecure,
                    page_url=page.final_url,
                )
                if finding is not None:
                    findings.append(finding)

            # 2) Inspect Playwright browser context cookies if Set-Cookie wasn't captured
            for cookie in page.cookies:
                cookie_name = str(cookie.get("name", ""))
                if not cookie_name or cookie_name in seen_cookies:
                    continue
                seen_cookies.add(cookie_name)

                same_site = str(cookie.get("sameSite") or "").strip()
                has_secure = bool(cookie.get("secure"))
                has_samesite = bool(same_site)
                samesite_none_insecure = same_site.lower() == "none" and not has_secure
                existing_attrs = [f"Path={cookie.get('path', '/')}"]
                if same_site:
                    existing_attrs.append(f"SameSite={same_site}")
                if has_secure:
                    existing_attrs.append("Secure")
                if cookie.get("httpOnly"):
                    existing_attrs.append("HttpOnly")

                finding = self._build_cookie_finding(
                    cookie_name=cookie_name,
                    redacted_val="***",
                    existing_attrs=existing_attrs,
                    has_httponly=bool(cookie.get("httpOnly")),
                    has_secure=has_secure,
                    has_samesite=has_samesite,
                    samesite_none_insecure=samesite_none_insecure,
                    page_url=page.final_url,
                )
                if finding is not None:
                    findings.append(finding)

        return findings

    def _check_dom_security(self, page: CrawledPage) -> list[RawFinding]:
        findings: list[RawFinding] = []
        if not page.html:
            return findings

        soup = BeautifulSoup(page.html, "html.parser")
        is_https = page.final_url.startswith("https://")

        if is_https:
            for tag in soup.find_all(["script", "iframe", "img"], src=True):
                src = str(tag.get("src", "")).strip()
                if src.startswith("http://"):
                    findings.append(
                        RawFinding(
                            rule_id=f"sec-mixed-content-{tag.name}",
                            category="security",
                            severity="high" if tag.name in ("script", "iframe") else "medium",
                            title=f"Mixed Content: Insecure HTTP <{tag.name}> Loaded on HTTPS Page",
                            description=(
                                f"Loading `{src}` over unencrypted HTTP inside an HTTPS page allows active man-in-the-middle tampering."
                            ),
                            element=str(tag)[:160],
                            before_code=str(tag)[:240],
                            after_code=str(tag).replace("http://", "https://", 1)[:240],
                            page_url=page.final_url,
                            source="dom",
                        )
                    )
                    break

        for form in soup.find_all("form", action=True):
            action = str(form.get("action", "")).strip()
            if action.startswith("http://"):
                findings.append(
                    RawFinding(
                        rule_id="sec-insecure-form-action",
                        category="security",
                        severity="high",
                        title="Form Submits Credentials or Data Over Unencrypted HTTP",
                        description=f"Form action `{action}` uses `http://` instead of `https://`, exposing submitted fields in transit.",
                        element=f'<form action="{action}">',
                        before_code=f'<form action="{action}" method="{form.get("method", "POST")}">',
                        after_code=f'<form action="{action.replace("http://", "https://", 1)}" method="{form.get("method", "POST")}">',
                        page_url=page.final_url,
                        source="dom",
                    )
                )
                break

        unsafe_blank_links = [
            a
            for a in soup.find_all("a", target="_blank")
            if "noopener" not in " ".join(a.get("rel") or []).lower()
        ]
        if unsafe_blank_links:
            sample = unsafe_blank_links[0]
            href = sample.get("href", "https://external.example")
            findings.append(
                RawFinding(
                    rule_id="sec-tabnabbing",
                    category="security",
                    severity="low",
                    title=f"{len(unsafe_blank_links)} External Link(s) Missing rel=\"noopener noreferrer\"",
                    description=(
                        "Links using `target=\"_blank\"` without `rel=\"noopener noreferrer\"` can leak window.opener access in older browsers."
                    ),
                    element=str(sample)[:140],
                    before_code=f'<a href="{href}" target="_blank">External Link</a>',
                    after_code=f'<a href="{href}" target="_blank" rel="noopener noreferrer">External Link</a>',
                    page_url=page.final_url,
                    source="dom",
                )
            )

        return findings

    def _check_js_secrets(self, page: CrawledPage) -> list[RawFinding]:
        findings: list[RawFinding] = []
        seen_matches: set[tuple[str, str]] = set()

        for asset in page.js_assets:
            content = asset.content
            if not content:
                continue
            for spec in SECRET_PATTERNS:
                for match in spec.pattern.finditer(content):
                    secret_val = match.group(1) if match.groups() else match.group(0)
                    # Reduce false positives on generic patterns by requiring sufficient entropy
                    if spec.rule_id == "sec-secret-generic":
                        if _shannon_entropy(secret_val) < 3.2:
                            continue
                        if any(
                            placeholder in secret_val.lower()
                            for placeholder in ("example", "placeholder", "your_", "xxxx", "changeme", "localhost")
                        ):
                            continue

                    dedup_key = (spec.rule_id, secret_val[:12])
                    if dedup_key in seen_matches:
                        continue
                    seen_matches.add(dedup_key)

                    masked = _mask_secret(secret_val)
                    snippet = _extract_line_snippet(content, match.start(), match.end())
                    redacted_snippet = snippet.replace(secret_val, masked)
                    asset_label = "inline <script>" if asset.inline else asset.url

                    findings.append(
                        RawFinding(
                            rule_id=spec.rule_id,
                            category="security",
                            severity=spec.severity,
                            title=spec.name,
                            description=f"{spec.description} Found in {asset_label}.",
                            element=f"{asset_label} ({masked})",
                            before_code=f"// Found in {asset_label}\n{redacted_snippet}",
                            after_code=(
                                f"// Move secret to server-side environment variable and proxy via API route\n"
                                f"// .env.local (server only — never prefix with NEXT_PUBLIC_)\n"
                                f"{spec.env_hint}=your_rotated_secret_here\n\n"
                                f"// In client code, call your backend proxy instead:\n"
                                f"const res = await fetch('/api/proxy', {{ method: 'POST' }});"
                            ),
                            page_url=page.final_url,
                            source="js-secrets",
                        )
                    )
                    # Cap duplicate detections of the same pattern per asset
                    break

        return findings
