"""Integration tests for FastAPI SSE endpoints and live Playwright + axe-core crawl."""

from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.agents.explorer import ExplorerAgent
from app.config import Settings
from app.main import create_app
from app.models import AuditRequest
from app.orchestrator import AuditOrchestrator


class VulnerableHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/bundle.js":
            body = b'const OPENAI_API_KEY = "sk-proj-TestLeak1234567890AbCdEfGhIjKlMnOp";\n'
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        html = (
            "<!DOCTYPE html>"
            "<html>"
            "<head><title>Vulnerable Test Page</title></head>"
            "<body style='background:#ffffff;color:#d4d4d8'>"
            "<h1>Demo</h1>"
            "<img src='data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA='>"
            "<button></button>"
            "<script src='/bundle.js'></script>"
            "</body>"
            "</html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Set-Cookie", "session_id=insecure_session_token_987654; Path=/")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def _start_local_test_server() -> tuple[socketserver.TCPServer, int]:
    server = socketserver.TCPServer(("127.0.0.1", 0), VulnerableHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_health_endpoint(tmp_path: Path) -> None:
    settings = Settings(artifact_dir=tmp_path, llm_provider="none")
    app = create_app(AuditOrchestrator(settings=settings))
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["llm_provider"] == "none"


def test_full_playwright_axe_sse_audit_flow(tmp_path: Path) -> None:
    server, port = _start_local_test_server()
    try:
        target_url = f"http://127.0.0.1:{port}/"
        settings = Settings(artifact_dir=tmp_path, llm_provider="none")
        app = create_app(AuditOrchestrator(settings=settings))

        with TestClient(app) as client:
            start_resp = client.post(
                "/api/audit",
                json={"url": target_url, "max_pages": 1, "include_vision": False},
            )
            assert start_resp.status_code == 200
            start_data = start_resp.json()
            job_id = start_data["job_id"]
            assert start_data["stream_url"].endswith(f"/api/audit/{job_id}/stream")

            events = []
            with client.stream("GET", f"/api/audit/{job_id}/stream") as stream_resp:
                assert stream_resp.status_code == 200
                for line in stream_resp.iter_lines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            event_types = [e["type"] for e in events]
            assert "status" in event_types
            assert "issue" in event_types
            assert event_types[-1] == "done"

            agents_seen = {e["agent"] for e in events if e["type"] == "status"}
            assert {"explorer", "a11y", "security", "fixer"}.issubset(agents_seen)

            issues = [e["data"] for e in events if e["type"] == "issue"]
            titles = " | ".join(i["title"] for i in issues)
            assert "Content-Security-Policy" in titles
            assert "OpenAI API Key" in titles
            assert "session_id" in titles

            done_event = events[-1]
            assert 0 <= done_event["security_score"] <= 100
            assert 0 <= done_event["a11y_score"] <= 100
            assert done_event["screenshot_url"].endswith(f"/api/audit/{job_id}/screenshot")

            # Verify screenshot endpoint returns valid PNG
            shot_resp = client.get(f"/api/audit/{job_id}/screenshot")
            assert shot_resp.status_code == 200
            assert shot_resp.headers["content-type"] == "image/png"
            assert shot_resp.content.startswith(b"\x89PNG")

            # Verify job summary endpoint
            summary_resp = client.get(f"/api/audit/{job_id}")
            assert summary_resp.status_code == 200
            summary = summary_resp.json()
            assert summary["status"] == "completed"
            assert len(summary["issues"]) == len(issues)
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "not-a-valid-url",
        "http://",
        "https://.example.com",
        "ftp://example.com",
        "javascript:alert(1)",
        "https://exa mple.com",
        "https://example.com:99999",
    ],
)
def test_rejects_malformed_urls(tmp_path: Path, bad_url: str) -> None:
    settings = Settings(artifact_dir=tmp_path, llm_provider="none")
    app = create_app(AuditOrchestrator(settings=settings))
    client = TestClient(app)

    resp = client.post("/api/audit", json={"url": bad_url})
    assert resp.status_code == 422


def test_accepts_valid_urls_and_normalizes() -> None:
    assert AuditRequest(url="example.com").url == "https://example.com"
    assert AuditRequest(url="example.com:8080/app").url == "https://example.com:8080/app"
    assert AuditRequest(url="http://localhost:3000").url == "http://localhost:3000"
    assert AuditRequest(url="http://127.0.0.1:8080/").url == "http://127.0.0.1:8080/"


@pytest.mark.asyncio
async def test_explorer_skips_off_origin_redirects(tmp_path: Path) -> None:
    external_server, ext_port = _start_local_test_server()

    class RedirectingHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/redirect-ext":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{ext_port}/")
                self.end_headers()
                return
            if self.path == "/about":
                body = b"<!DOCTYPE html><html lang='en'><head><title>About</title></head><body><h1>About</h1></body></html>"
            else:
                body = (
                    "<!DOCTYPE html><html lang='en'><head><title>Home</title></head><body>"
                    "<a href='/redirect-ext'>External Redirect</a>"
                    "<a href='/about'>About</a>"
                    "</body></html>"
                ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    main_server = socketserver.TCPServer(("127.0.0.1", 0), RedirectingHandler)
    main_port = main_server.server_address[1]
    thread = threading.Thread(target=main_server.serve_forever, daemon=True)
    thread.start()

    try:
        settings = Settings(artifact_dir=tmp_path, llm_provider="none")
        explorer = ExplorerAgent(settings=settings)
        crawl = await explorer.crawl(
            job_id="test-redirect",
            target_url=f"http://127.0.0.1:{main_port}/",
            max_pages=3,
        )
        crawled_urls = [p.final_url for p in crawl.pages]
        assert len(crawled_urls) == 2
        assert all(f"127.0.0.1:{main_port}" in u for u in crawled_urls)
        assert not any(f"127.0.0.1:{ext_port}" in u for u in crawled_urls)
    finally:
        main_server.shutdown()
        main_server.server_close()
        external_server.shutdown()
        external_server.server_close()


def test_failed_crawl_emits_terminal_failed_done_event(tmp_path: Path) -> None:
    # Reserve and immediately close an ephemeral port so connection is refused
    temp_srv = socketserver.TCPServer(("127.0.0.1", 0), VulnerableHandler)
    unused_port = temp_srv.server_address[1]
    temp_srv.server_close()

    settings = Settings(artifact_dir=tmp_path, llm_provider="none", crawl_timeout_ms=5000)
    app = create_app(AuditOrchestrator(settings=settings))

    with TestClient(app) as client:
        start_resp = client.post(
            "/api/audit",
            json={"url": f"http://127.0.0.1:{unused_port}/", "max_pages": 1, "include_vision": False},
        )
        assert start_resp.status_code == 200
        job_id = start_resp.json()["job_id"]

        events = []
        with client.stream("GET", f"/api/audit/{job_id}/stream") as stream_resp:
            assert stream_resp.status_code == 200
            for line in stream_resp.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))

        done_event = events[-1]
        assert done_event["type"] == "done"
        assert done_event["status"] == "failed"
        assert done_event["error"]

        summary = client.get(f"/api/audit/{job_id}").json()
        assert summary["status"] == "failed"
        assert summary["security_score"] is None
        assert summary["a11y_score"] is None
        assert summary["error"]


def test_custom_gemini_api_key_used_per_job_and_scrubbed(tmp_path: Path, monkeypatch) -> None:
    server, port = _start_local_test_server()
    captured_headers: list[dict[str, str]] = []
    captured_urls: list[str] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "issues": [],
                                            "patches": [
                                                {
                                                    "id": "sec-001",
                                                    "severity": "critical",
                                                    "description": "Custom key patch",
                                                    "before_code": "// before",
                                                    "after_code": "// custom-key-after",
                                                }
                                            ],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def post(self, url: str, headers: dict | None = None, json: dict | None = None):
            captured_urls.append(url)
            captured_headers.append(headers or {})
            return FakeResponse()

    monkeypatch.setattr("app.llm.httpx.AsyncClient", FakeAsyncClient)

    try:
        secret_key = "AIzaTestCustomKey1234567890"
        settings = Settings(artifact_dir=tmp_path, llm_provider="none")
        orch = AuditOrchestrator(settings=settings)
        app = create_app(orch)

        with TestClient(app) as client:
            start_resp = client.post(
                "/api/audit",
                json={
                    "url": f"http://127.0.0.1:{port}/",
                    "max_pages": 1,
                    "include_vision": True,
                    "gemini_api_key": f"  {secret_key}  ",
                },
            )
            assert start_resp.status_code == 200
            job_id = start_resp.json()["job_id"]

            events = []
            with client.stream("GET", f"/api/audit/{job_id}/stream") as stream_resp:
                for line in stream_resp.iter_lines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            # Verify Gemini was called with the custom key in header (not URL query string)
            assert captured_headers
            assert all(h.get("x-goog-api-key") == secret_key for h in captured_headers)
            assert all(secret_key not in u for u in captured_urls)

            # Verify Fixer used the custom Gemini response
            issues = [e["data"] for e in events if e["type"] == "issue"]
            assert any(i["after_code"] == "// custom-key-after" for i in issues)

            # Verify the secret key is scrubbed from memory and never leaked in job summary
            summary = client.get(f"/api/audit/{job_id}").json()
            assert secret_key not in json.dumps(summary)
            job = orch.get_job(job_id)
            assert job is not None
            assert job.request.gemini_api_key is None
    finally:
        server.shutdown()
        server.server_close()
