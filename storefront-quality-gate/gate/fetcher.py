"""Polite, read-only fetching.

Guarantees:
  * Only GET requests leave the browser or the HTTP client. Every other method is aborted
    and logged, so a script that tries to POST (add-to-cart, newsletter, analytics beacons) is stopped.
  * Nothing is clicked, typed or submitted, and the browser context starts with no cookies and
    no login.
  * robots.txt of the storefront host is honoured for page navigations, same-host subresources
    and sitemap fetches.
  * At most one page fetch (navigation or plain HTTP GET) every `interval` seconds (default 2).
  * User agent: IL-MAKIAGE-QualityGate/1.0
Images, media and fonts are not downloaded (their <img> tags stay in the DOM for the alt check).
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import requests
from lxml import etree

from gate import USER_AGENT
from gate.checks.page import ROBOTS_DISALLOWED
from gate.config import PageSpec
from gate.extract import extract
from gate.models import PageData, SiteData, SitemapInfo

log = logging.getLogger("gate.fetch")

BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}


class RateLimiter:
    def __init__(self, interval: float = 2.0):
        self.interval = interval
        self._last = 0.0

    def wait(self) -> None:
        delay = self._last + self.interval - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()


class Http:
    """GET-only HTTP client for robots.txt and sitemaps. Offline mode reads files instead."""

    def __init__(self, limiter: RateLimiter, offline_dir: Path | None = None, timeout: float = 30):
        self.limiter = limiter
        self.offline_dir = offline_dir
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.count = 0

    def get(self, url: str) -> tuple[int | None, str, str | None]:
        """Return (status, text, error)."""
        if self.offline_dir is not None:
            f = self.offline_dir / "site" / _offline_name(url)
            return (200, f.read_text(encoding="utf-8"), None) if f.exists() else (404, "", None)
        self.limiter.wait()
        self.count += 1
        try:
            r = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            return r.status_code, r.text, None
        except requests.RequestException as e:
            return None, "", type(e).__name__


def _offline_name(url: str) -> str:
    path = urlsplit(url).path.strip("/") or "index"
    return re.sub(r"[^\w.-]+", "_", path)


class Robots:
    def __init__(self, base_url: str, http: Http):
        self.host = urlsplit(base_url).netloc.lower()
        self.url = urljoin(base_url, "/robots.txt")
        self.status, self.text, self.error = http.get(self.url)
        self.parser = robotparser.RobotFileParser()
        if self.status == 200:
            self.parser.parse(self.text.splitlines())
        elif self.status is not None and 400 <= self.status < 500:
            self.parser.parse([])  # no robots.txt: everything allowed
        else:
            # robots.txt unreachable (5xx / network): be conservative, crawl nothing.
            self.parser.parse(["User-agent: *", "Disallow: /"])
        self.sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", self.text) if self.status == 200 else []

    def allowed(self, url: str) -> bool:
        if urlsplit(url).netloc.lower() != self.host:
            return True  # robots.txt of other hosts doesn't govern our page fetches
        return self.parser.can_fetch(USER_AGENT, url)


def collect_site_data(base_url: str, http: Http, robots: Robots, max_children: int = 20) -> SiteData:
    site = SiteData(base_url=base_url, robots_txt_status=robots.status, robots_sitemaps=robots.sitemaps)
    queue = list(robots.sitemaps)
    seen: set[str] = set()
    while queue and len(seen) < max_children + len(robots.sitemaps):
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        if not robots.allowed(url):
            site.sitemaps.append(SitemapInfo(url=url, status_code=None, error="disallowed by robots.txt"))
            continue
        status, text, err = http.get(url)
        info = SitemapInfo(url=url, status_code=status, error=err)
        if status == 200 and text:
            try:
                root = etree.fromstring(text.encode("utf-8"), parser=etree.XMLParser(recover=True, huge_tree=True))
                tag = etree.QName(root).localname if root is not None else None
                info.kind = tag
                ns = {"s": root.nsmap.get(None, "http://www.sitemaps.org/schemas/sitemap/0.9")}
                info.lastmods = [x.strip() for x in root.xpath("//s:lastmod/text()", namespaces=ns)][:5000]
                if tag == "sitemapindex":
                    info.children = [x.strip() for x in root.xpath("//s:sitemap/s:loc/text()", namespaces=ns)]
                    queue.extend(info.children[:max_children])
            except Exception as e:  # malformed XML
                info.error = f"invalid XML ({type(e).__name__})"
        site.sitemaps.append(info)
    status, _, _ = http.get(urljoin(base_url, "/sitemap.xml"))
    site.sitemap_xml_status = status
    return site


def _launch(pw):
    kwargs = {}
    exe = os.environ.get("CHROMIUM_PATH")
    if exe:
        kwargs["executable_path"] = exe
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        kwargs["proxy"] = {"server": proxy}
    try:
        return pw.chromium.launch(**kwargs)
    except Exception:
        if "executable_path" in kwargs or not Path("/opt/pw-browsers/chromium").exists():
            raise
        return pw.chromium.launch(executable_path="/opt/pw-browsers/chromium", **kwargs)


class Crawler:
    def __init__(self, base_url: str, settings: dict, interval: float = 2.0, offline_dir: Path | None = None,
                 save_html: Path | None = None):
        self.base_url = base_url
        self.save_html = save_html
        self.settings = settings
        self.offline_dir = offline_dir
        self.limiter = RateLimiter(0 if offline_dir else interval)
        self.http = Http(self.limiter, offline_dir)
        self.blocked: list[str] = []  # non-GET requests we stopped
        self.navigations = 0
        self._navigated = False

    # -- browser guard -------------------------------------------------------------------------
    def _guard(self, robots: Robots):
        def handler(route, request):
            # Non-GET never leaves the browser. Answering with an empty 204 (instead of aborting) keeps
            # the browser on the current page if a script submits a form.
            if request.method != "GET":
                self.blocked.append(f"{request.method} {request.url[:120]}")
                log.info("blocked %s %s", request.method, request.url[:120])
                return route.fulfill(status=204, body="")
            # Only the first top-level navigation per page is ours; script redirects after that
            # (geo pop-ups, location.href = ...) are suppressed the same way.
            if request.is_navigation_request() and request.frame.parent_frame is None:
                if self._navigated:
                    log.info("suppressed script navigation to %s", request.url[:120])
                    return route.fulfill(status=204, body="")
                self._navigated = True
            if request.resource_type in BLOCKED_RESOURCE_TYPES:
                return route.abort("blockedbyclient")
            if not robots.allowed(request.url):
                return route.abort("blockedbyclient")
            if self.offline_dir is not None:
                return self._serve_offline(route, request)
            return route.continue_()
        return handler

    def _serve_offline(self, route, request):
        if request.resource_type != "document":
            return route.abort("blockedbyclient")
        page_id = self._offline_ids.get(request.url.rstrip("/"))
        f = self.offline_dir / f"{page_id}.html" if page_id else None
        if f is None or not f.exists():
            return route.fulfill(status=404, body="not found", content_type="text/html")
        return route.fulfill(status=200, body=f.read_text(encoding="utf-8"), content_type="text/html; charset=utf-8")

    # -- main ----------------------------------------------------------------------------------
    def run(self, specs: list[PageSpec], max_children: int = 20) -> tuple[list[PageData], SiteData]:
        from playwright.sync_api import sync_playwright

        robots = Robots(self.base_url, self.http)
        site = collect_site_data(self.base_url, self.http, robots, max_children)
        self._offline_ids = {s.url.rstrip("/"): s.id for s in specs}
        pages: list[PageData] = []
        with sync_playwright() as pw:
            browser = _launch(pw)
            context = browser.new_context(
                user_agent=USER_AGENT, viewport={"width": 1366, "height": 900},
                locale="en-US", service_workers="block", java_script_enabled=True,
            )
            context.route("**/*", self._guard(robots))
            try:
                for spec in specs:
                    pages.append(self._fetch_page(context, spec, robots))
            finally:
                context.close()
                browser.close()
        return pages, site

    def _fetch_page(self, context, spec: PageSpec, robots: Robots) -> PageData:
        if not robots.allowed(spec.url):
            log.warning("%s: disallowed by robots.txt, skipped", spec.id)
            return PageData(spec=spec, error=ROBOTS_DISALLOWED)
        page = context.new_page()
        page.on("dialog", lambda d: d.dismiss())
        try:
            self.limiter.wait()
            self.navigations += 1
            self._navigated = False
            log.info("GET %s", spec.url)
            # "commit" returns as soon as the response arrives; a script that starts another navigation
            # (stopped by the guard) can then not leave goto() waiting.
            response = page.goto(spec.url, wait_until="commit", timeout=60_000)
            # Playwright's own load-state tracking can wait forever after a stopped script navigation,
            # so wait on the document itself.
            page.wait_for_function("document.readyState !== 'loading'", timeout=60_000)
            if self.offline_dir is None:
                try:
                    page.wait_for_load_state("networkidle", timeout=15_000)
                except Exception:
                    pass
                # Scroll (read-only) so lazy widgets such as review summaries render.
                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                page.wait_for_timeout(1200)
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(800)
            data = extract(page, spec, response, self.settings)
            if self.save_html is not None:  # rendered HTML, e.g. to turn into a test fixture
                self.save_html.mkdir(parents=True, exist_ok=True)
                (self.save_html / f"{spec.id}.html").write_text(page.content(), encoding="utf-8")
            return data
        except Exception as e:
            msg = str(e).splitlines()[0][:200]
            log.warning("%s: %s", spec.id, msg)
            return PageData(spec=spec, error=msg)
        finally:
            page.close()
