"""Polite, read-only fetching (same guarantees as the Storefront Quality Gate).

* Only GET leaves the browser. Any other method (add-to-cart, newsletter, beacons) is answered
  locally with an empty 204 and logged; it never reaches a server. Nothing is clicked or typed,
  and the browser starts with no cookies and no login.
* Only the first top-level navigation per page is followed; script redirects after it are stopped.
* robots.txt of the storefront host is honoured for pages and same-host subresources.
  If robots.txt can't be read (5xx/network), nothing is fetched.
* At most one page every 2 seconds. Images, fonts and media are not downloaded.
* User agent: IL-MAKIAGE-CatalogueKit/1.0
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import requests

from kit import USER_AGENT

log = logging.getLogger("kit.fetch")
BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
MIN_INTERVAL = 2.0


@dataclass
class Fetched:
    url: str
    final_url: str | None
    status: int | None
    html: str
    error: str | None = None


class RateLimiter:
    def __init__(self, interval: float = MIN_INTERVAL):
        self.interval = interval
        self._last = 0.0

    def wait(self) -> None:
        delay = self._last + self.interval - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()


class Robots:
    def __init__(self, base_url: str, limiter: RateLimiter):
        self.host = urlsplit(base_url).netloc.lower()
        self.parser = robotparser.RobotFileParser()
        limiter.wait()
        try:
            r = requests.get(urljoin(base_url, "/robots.txt"), headers={"User-Agent": USER_AGENT}, timeout=30)
            status, text = r.status_code, r.text
        except requests.RequestException:
            status, text = None, ""
        if status == 200:
            self.parser.parse(text.splitlines())
        elif status is not None and 400 <= status < 500:
            self.parser.parse([])
        else:
            self.parser.parse(["User-agent: *", "Disallow: /"])
        self.status = status

    def allowed(self, url: str) -> bool:
        if urlsplit(url).netloc.lower() != self.host:
            return True
        return self.parser.can_fetch(USER_AGENT, url)


def _launch(pw):
    kwargs = {}
    if os.environ.get("CHROMIUM_PATH"):
        kwargs["executable_path"] = os.environ["CHROMIUM_PATH"]
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        kwargs["proxy"] = {"server": proxy}
    try:
        return pw.chromium.launch(**kwargs)
    except Exception:
        if "executable_path" in kwargs or not Path("/opt/pw-browsers/chromium").exists():
            raise
        return pw.chromium.launch(executable_path="/opt/pw-browsers/chromium", **kwargs)


class Fetcher:
    """Fetch rendered HTML for a list of URLs. Use as a context manager."""

    def __init__(self, base_url: str, interval: float = MIN_INTERVAL):
        self.base_url = base_url
        self.limiter = RateLimiter(max(interval, MIN_INTERVAL))
        self.blocked: list[str] = []
        self.navigations = 0
        self._navigated = False

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self.robots = Robots(self.base_url, self.limiter)
        self._pw = sync_playwright().start()
        self._browser = _launch(self._pw)
        self._ctx = self._browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 900},
                                              locale="en-US", service_workers="block")
        self._ctx.route("**/*", self._guard)
        return self

    def __exit__(self, *exc):
        self._ctx.close()
        self._browser.close()
        self._pw.stop()

    def _guard(self, route, request):
        if request.method != "GET":
            self.blocked.append(f"{request.method} {request.url[:120]}")
            return route.fulfill(status=204, body="")
        if request.is_navigation_request() and request.frame.parent_frame is None:
            if self._navigated:
                log.info("suppressed script navigation to %s", request.url[:120])
                return route.fulfill(status=204, body="")
            self._navigated = True
        if request.resource_type in BLOCKED_RESOURCE_TYPES or not self.robots.allowed(request.url):
            return route.abort("blockedbyclient")
        return route.continue_()

    def get(self, url: str) -> Fetched:
        if not self.robots.allowed(url):
            return Fetched(url, None, None, "", "Disallowed by robots.txt")
        page = self._ctx.new_page()
        page.on("dialog", lambda d: d.dismiss())
        try:
            self.limiter.wait()
            self.navigations += 1
            self._navigated = False
            log.info("GET %s", url)
            resp = page.goto(url, wait_until="commit", timeout=60_000)
            page.wait_for_function("document.readyState !== 'loading'", timeout=60_000)
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except Exception:
                pass
            # Scroll (read-only) so lazy blocks such as reviews and FAQs render.
            for y in (0.33, 0.66, 1.0, 0):
                page.evaluate(f"window.scrollTo(0, document.body.scrollHeight * {y})")
                page.wait_for_timeout(700)
            return Fetched(url, page.url, resp.status if resp else None, page.content())
        except Exception as e:
            return Fetched(url, None, None, "", str(e).splitlines()[0][:200])
        finally:
            page.close()
