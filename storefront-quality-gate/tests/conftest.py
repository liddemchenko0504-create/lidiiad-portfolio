"""Test helpers.

HTML fixtures are served to a real Chromium through Playwright routing (no network), and read
with the same gate.extract.extract() the nightly crawl uses. Rules are evaluated with the real
config/rules.yaml so the tests also cover thresholds and params.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from gate.config import PageSpec, load_config
from gate.engine import evaluate
from gate.extract import extract
from gate.models import PageData, SiteData

FIX = Path(__file__).parent / "fixtures"
BASE = "https://www.ilmakiage.com"


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    from gate.fetcher import _launch

    with sync_playwright() as pw:
        b = _launch(pw)
        yield b
        b.close()


def make_spec(id="p", url=f"{BASE}/x", type="pdp", market="US", group=None, label=None) -> PageSpec:
    return PageSpec(id=id, url=url, type=type, market=market, label=label or id, group=group)


@pytest.fixture
def load(browser, cfg):
    """load("pdp_good.html", id=..., url=..., type=..., market=..., group=...) -> PageData"""
    context = browser.new_context()

    def _load(fixture: str, status: int = 200, headers: dict | None = None, **spec_kw) -> PageData:
        spec = make_spec(**spec_kw)
        html = (FIX / fixture).read_text(encoding="utf-8")

        def handler(route, request):
            if request.resource_type == "document" and request.url.rstrip("/") == spec.url.rstrip("/"):
                return route.fulfill(status=status, body=html, headers={"content-type": "text/html; charset=utf-8",
                                                                         **(headers or {})})
            return route.abort()

        page = context.new_page()
        page.route("**/*", handler)
        resp = page.goto(spec.url, wait_until="domcontentloaded")
        data = extract(page, spec, resp, cfg.settings)
        page.close()
        return data

    yield _load
    context.close()


@pytest.fixture
def run_rule(cfg):
    """run_rule("R01", page, others=[...], site=SiteData) -> Row for that page (or the _site row)."""

    def _run(rule_id: str, page: PageData | None = None, others: list[PageData] = (), site: SiteData | None = None):
        rule = next(r for r in cfg.rules if r.id == rule_id)
        pages = ([page] if page else []) + list(others)
        rows = evaluate([rule], pages, site or SiteData(base_url=BASE), cfg.settings)
        if rule.site:
            return rows[0]
        return next(r for r in rows if r.page_id == page.spec.id)

    return _run
