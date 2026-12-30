"""Unit tests for the Security Agent."""

import pytest

from app.agents.security import SecurityAgent
from app.models import CrawlResult, CrawledPage, JSAsset


@pytest.mark.asyncio
async def test_security_agent_detects_headers_cookies_and_leaked_secrets() -> None:
    fake_openai_key = "sk-proj-" + ("AbCdEf1234567890" * 2)
    fake_aws_key = "AKIAIOSFODNN7EXAMPLZ"

    page = CrawledPage(
        url="https://app.example.test",
        final_url="https://app.example.test",
        status_code=200,
        title="Test App",
        html=(
            '<html><body>'
            '<script src="https://app.example.test/app.js"></script>'
            '<a href="https://evil.test" target="_blank">External</a>'
            '</body></html>'
        ),
        headers={
            "content-type": "text/html",
            "x-powered-by": "Express",
        },
        set_cookie_headers=[
            "session_id=supersecretcookievalue12345; Path=/",
        ],
        js_assets=[
            JSAsset(
                url="https://app.example.test/app.js",
                inline=False,
                content=(
                    f'const cfg = {{ openai: "{fake_openai_key}", aws: "{fake_aws_key}" }};\n'
                ),
            )
        ],
    )
    crawl = CrawlResult(target_url=page.url, pages=[page], total_js_files=1)

    agent = SecurityAgent()
    findings = await agent.analyze(crawl)
    rule_ids = {f.rule_id for f in findings}

    assert "sec-missing-csp" in rule_ids
    assert "sec-missing-hsts" in rule_ids
    assert "sec-missing-xfo" in rule_ids
    assert "sec-missing-xcto" in rule_ids
    assert "sec-cookie-session_id" in rule_ids
    assert "sec-secret-openai" in rule_ids
    assert "sec-secret-aws" in rule_ids
    assert "sec-tabnabbing" in rule_ids

    # Ensure raw full secret values are masked in public findings
    openai_finding = next(f for f in findings if f.rule_id == "sec-secret-openai")
    assert fake_openai_key not in openai_finding.before_code
    assert fake_openai_key not in openai_finding.element


@pytest.mark.asyncio
async def test_security_agent_passes_hardened_headers_and_cookies() -> None:
    page = CrawledPage(
        url="https://secure.example.test",
        final_url="https://secure.example.test",
        status_code=200,
        html="<html><body><a href='https://partner.test' target='_blank' rel='noopener noreferrer'>Ok</a></body></html>",
        headers={
            "content-security-policy": "default-src 'self'; frame-ancestors 'none';",
            "strict-transport-security": "max-age=31536000; includeSubDomains",
            "x-content-type-options": "nosniff",
            "referrer-policy": "strict-origin-when-cross-origin",
            "permissions-policy": "camera=(), microphone=()",
        },
        set_cookie_headers=[
            "session_id=abc1234567890; Path=/; HttpOnly; Secure; SameSite=Lax",
        ],
        js_assets=[
            JSAsset(url="https://secure.example.test/main.js", content="console.log('clean');")
        ],
    )
    crawl = CrawlResult(target_url=page.url, pages=[page], total_js_files=1)

    findings = await SecurityAgent().analyze(crawl)
    assert findings == []


@pytest.mark.asyncio
async def test_security_agent_evaluates_cookies_contextually() -> None:
    page = CrawledPage(
        url="https://app.example.test",
        final_url="https://app.example.test",
        status_code=200,
        html="<html><body></body></html>",
        headers={
            "content-security-policy": "default-src 'self'; frame-ancestors 'none';",
            "strict-transport-security": "max-age=31536000; includeSubDomains",
            "x-content-type-options": "nosniff",
            "referrer-policy": "strict-origin-when-cross-origin",
            "permissions-policy": "camera=(), microphone=()",
        },
        set_cookie_headers=[
            "XSRF-TOKEN=token123; Path=/",
            "theme=dark; Path=/; Secure; SameSite=Lax",
            "language=en; Path=/",
            "auth_token=supersecrettoken12345; Path=/",
        ],
    )
    crawl = CrawlResult(target_url=page.url, pages=[page])

    findings = await SecurityAgent().analyze(crawl)
    by_rule = {f.rule_id: f for f in findings}

    # Client preference cookie with Secure + SameSite should NOT be flagged for missing HttpOnly
    assert "sec-cookie-theme" not in by_rule

    # Client preference cookie missing Secure on HTTPS is low severity and does not require HttpOnly
    lang_finding = by_rule["sec-cookie-language"]
    assert lang_finding.severity == "low"
    assert "HttpOnly" not in lang_finding.title

    # CSRF double-submit cookie does NOT require HttpOnly
    xsrf_finding = by_rule["sec-cookie-xsrf-token"]
    assert xsrf_finding.severity == "medium"
    assert "HttpOnly" not in xsrf_finding.title
    assert "HttpOnly" not in xsrf_finding.after_code

    # Auth/session cookie MUST require HttpOnly, Secure, and SameSite at high severity
    auth_finding = by_rule["sec-cookie-auth_token"]
    assert auth_finding.severity == "high"
    assert "HttpOnly" in auth_finding.title
    assert "HttpOnly" in auth_finding.after_code
