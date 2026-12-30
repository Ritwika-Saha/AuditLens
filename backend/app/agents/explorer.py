"""Explorer Agent: Playwright-based crawler capturing DOM, screenshots, headers, cookies, JS assets, and axe-core data."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import Page, Response, async_playwright

from app.config import Settings, get_settings
from app.models import CrawlResult, CrawledPage, JSAsset

logger = logging.getLogger(__name__)

SKIP_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".mp4",
    ".mp3",
    ".woff",
    ".woff2",
    ".ttf",
    ".css",
)


def _load_axe_script() -> str | None:
    """Locate bundled axe.min.js from axe-playwright-python or local assets."""
    local_asset = Path(__file__).resolve().parent.parent.parent / "assets" / "axe.min.js"
    if local_asset.exists():
        return local_asset.read_text(encoding="utf-8")

    try:
        import axe_playwright_python  # type: ignore[import-untyped]

        pkg_dir = Path(axe_playwright_python.__file__).resolve().parent
        for candidate in pkg_dir.rglob("axe*.js"):
            if candidate.is_file() and candidate.stat().st_size > 50_000:
                return candidate.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return None


async def _run_axe_in_page(page: Page, axe_script: str | None) -> dict[str, Any] | None:
    """Inject axe-core into the loaded Playwright page and return violation results."""
    try:
        if axe_script:
            await page.add_script_tag(content=axe_script)
            return await page.evaluate(
                "async () => await window.axe.run(document, { resultTypes: ['violations', 'incomplete'] })"
            )

        # Fallback: try axe-playwright-python wrapper if available
        from axe_playwright_python.async_playwright import Axe  # type: ignore[import-untyped]

        axe = Axe()
        results = await axe.run(page)
        return getattr(results, "response", None) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("axe-core execution failed on %s: %s", page.url, exc)
        return None


def _origin_of(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _extract_same_origin_links(
    html: str,
    base_url: str,
    allowed_origin: str | None = None,
    limit: int = 12,
) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    target_origin = allowed_origin or _origin_of(base_url)
    found: list[str] = []
    seen: set[str] = {base_url.split("#", 1)[0].rstrip("/")}

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href", "")).strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(base_url, raw_href)
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            continue
        if _origin_of(absolute) != target_origin:
            continue
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
        if parsed.query:
            clean_url = f"{clean_url}?{parsed.query}"
        if parsed.path.lower().endswith(SKIP_EXTENSIONS):
            continue
        normalized = clean_url.rstrip("/")
        if normalized in seen:
            continue
        seen.add(normalized)
        found.append(clean_url)
        if len(found) >= limit:
            break
    return found


class ExplorerAgent:
    """Crawls a target URL with Playwright and collects all artifacts needed by downstream agents."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._axe_script = _load_axe_script()

    async def crawl(
        self,
        job_id: str,
        target_url: str,
        max_pages: int | None = None,
        emit_status: Callable[[str], Awaitable[None] | None] | None = None,
    ) -> CrawlResult:
        page_limit = max_pages or self.settings.max_crawl_pages
        job_dir = self.settings.artifact_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        async def _notify(msg: str) -> None:
            if emit_status:
                res = emit_status(msg)
                if res is not None:
                    await res

        await _notify(f"Launching headless Chromium and navigating to {target_url}...")

        crawled_pages: list[CrawledPage] = []
        errors: list[str] = []
        visited: set[str] = set()
        queue: list[str] = [target_url]
        total_js = 0
        allowed_origin: str | None = None

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=self.settings.playwright_headless,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                ignore_https_errors=True,
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 AuditLens/1.0"
                ),
            )

            try:
                while queue and len(crawled_pages) < page_limit:
                    current_url = queue.pop(0)
                    norm_key = current_url.split("#", 1)[0].rstrip("/")
                    if norm_key in visited:
                        continue
                    visited.add(norm_key)

                    page_index = len(crawled_pages) + 1
                    crawled_page = await self._crawl_single_page(
                        context=context,
                        url=current_url,
                        page_index=page_index,
                        job_dir=job_dir,
                        allowed_origin=allowed_origin,
                    )
                    if crawled_page is None:
                        continue

                    if allowed_origin is None and not crawled_page.load_error:
                        allowed_origin = _origin_of(crawled_page.final_url)

                    visited.add(crawled_page.final_url.split("#", 1)[0].rstrip("/"))
                    crawled_pages.append(crawled_page)
                    total_js += len(crawled_page.js_assets)

                    if crawled_page.load_error:
                        errors.append(f"{current_url}: {crawled_page.load_error}")
                    else:
                        for link in crawled_page.links:
                            if link.split("#", 1)[0].rstrip("/") not in visited and len(queue) < page_limit * 3:
                                queue.append(link)

                    if page_index == 1 and not crawled_page.load_error:
                        await _notify(
                            f"Captured DOM snapshot, screenshot, {len(crawled_page.headers)} headers, "
                            f"and {len(crawled_page.js_assets)} JS assets on {urlparse(crawled_page.final_url).hostname or current_url}."
                        )
            finally:
                await context.close()
                await browser.close()

        primary_screenshot = next(
            (p.screenshot_path for p in crawled_pages if p.screenshot_path),
            None,
        )

        if len(crawled_pages) > 1:
            await _notify(
                f"Crawl complete: inspected {len(crawled_pages)} route(s) and {total_js} JavaScript bundle(s)/scripts."
            )

        return CrawlResult(
            target_url=target_url,
            pages=crawled_pages,
            primary_screenshot_path=primary_screenshot,
            total_js_files=total_js,
            errors=errors,
        )

    async def _crawl_single_page(
        self,
        context: Any,
        url: str,
        page_index: int,
        job_dir: Path,
        allowed_origin: str | None = None,
    ) -> CrawledPage | None:
        page: Page = await context.new_page()
        console_errors: list[str] = []
        intercepted_js: dict[str, str] = {}

        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: console_errors.append(str(err)))

        async def _on_response(resp: Response) -> None:
            try:
                if len(intercepted_js) >= self.settings.max_js_files_per_page:
                    return
                ctype = (resp.headers.get("content-type") or "").lower()
                if resp.request.resource_type == "script" or "javascript" in ctype:
                    body = await resp.text()
                    intercepted_js[resp.url] = body[: self.settings.max_js_bytes]
            except Exception:  # noqa: BLE001
                pass

        page.on("response", _on_response)

        headers: dict[str, str] = {}
        set_cookie_headers: list[str] = []
        status_code: int | None = None
        load_error: str | None = None

        try:
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=self.settings.crawl_timeout_ms,
            )
            # Give client-side apps a brief window to hydrate & settle network scripts
            try:
                await page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:  # noqa: BLE001
                pass

            if response is not None:
                status_code = response.status
                headers = dict(response.headers)
                try:
                    raw_headers = await response.headers_array()
                    set_cookie_headers = [
                        h["value"]
                        for h in raw_headers
                        if h["name"].lower() == "set-cookie"
                    ]
                except Exception:  # noqa: BLE001
                    if "set-cookie" in headers:
                        set_cookie_headers = [headers["set-cookie"]]

            final_url = page.url
            if allowed_origin and _origin_of(final_url) != allowed_origin:
                logger.info("Skipping off-origin redirect from %s to %s", url, final_url)
                return None

            html = await page.content()
            title = await page.title()
            cookies = await context.cookies(final_url)

            screenshot_file = job_dir / f"page_{page_index}.png"
            await page.screenshot(path=str(screenshot_file), full_page=False)

            axe_results = await _run_axe_in_page(page, self._axe_script)
            js_assets = await self._collect_js_assets(html, final_url, intercepted_js)
            links = _extract_same_origin_links(
                html,
                final_url,
                allowed_origin=allowed_origin or _origin_of(final_url),
            )

            return CrawledPage(
                url=url,
                final_url=final_url,
                status_code=status_code,
                title=title,
                html=html,
                headers=headers,
                set_cookie_headers=set_cookie_headers,
                cookies=cookies,
                js_assets=js_assets,
                links=links,
                console_errors=console_errors[:25],
                screenshot_path=str(screenshot_file),
                axe_results=axe_results,
            )
        except Exception as exc:  # noqa: BLE001
            load_error = str(exc)
            logger.warning("Failed to crawl %s: %s", url, exc)
            return CrawledPage(
                url=url,
                final_url=url,
                status_code=status_code,
                headers=headers,
                set_cookie_headers=set_cookie_headers,
                console_errors=console_errors[:25],
                load_error=load_error,
            )
        finally:
            await page.close()

    async def _collect_js_assets(
        self,
        html: str,
        base_url: str,
        intercepted_js: dict[str, str],
    ) -> list[JSAsset]:
        assets: list[JSAsset] = []
        soup = BeautifulSoup(html, "html.parser")
        max_bytes = self.settings.max_js_bytes

        # 1) Inline scripts
        inline_idx = 0
        for script in soup.find_all("script"):
            src = script.get("src")
            if not src:
                text = (script.string or script.get_text() or "").strip()
                if text:
                    inline_idx += 1
                    assets.append(
                        JSAsset(
                            url=f"{base_url}#inline-script-{inline_idx}",
                            inline=True,
                            content=text[:max_bytes],
                            truncated=len(text) > max_bytes,
                        )
                    )

        # 2) Intercepted script responses
        seen_urls: set[str] = set()
        for js_url, content in intercepted_js.items():
            seen_urls.add(js_url)
            assets.append(
                JSAsset(
                    url=js_url,
                    inline=False,
                    content=content,
                    truncated=len(content) >= max_bytes,
                )
            )

        # 3) Any external <script src> missed by interception
        pending_urls: list[str] = []
        for script in soup.find_all("script", src=True):
            abs_url = urljoin(base_url, str(script["src"]).strip())
            if abs_url not in seen_urls and abs_url.startswith(("http://", "https://")):
                seen_urls.add(abs_url)
                pending_urls.append(abs_url)

        remaining_slots = max(0, self.settings.max_js_files_per_page - len(intercepted_js))
        if pending_urls and remaining_slots > 0:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=True, verify=False) as client:
                for js_url in pending_urls[:remaining_slots]:
                    try:
                        resp = await client.get(js_url)
                        if resp.status_code < 400 and resp.text:
                            assets.append(
                                JSAsset(
                                    url=js_url,
                                    inline=False,
                                    content=resp.text[:max_bytes],
                                    truncated=len(resp.text) > max_bytes,
                                )
                            )
                    except Exception:  # noqa: BLE001
                        continue

        return assets
