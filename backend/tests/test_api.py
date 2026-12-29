"""Integration tests for FastAPI SSE endpoints and live Playwright + axe-core crawl."""

from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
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
