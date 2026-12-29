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
