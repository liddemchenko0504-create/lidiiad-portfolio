import json
import shutil
import time

import pytest
from conftest import FIX, PAGES, page, policy

from kit import USER_AGENT
from kit.fetch import Fetcher, RateLimiter, Robots
from kit.gaps import Ctx, headline, load_requirements, page_gaps
from kit.generate import feed, jsonld as gen
from kit.generate import ucp

FIELDS, DOCS = load_requirements()


def gaps_for(key, market, country="US"):
    pages = [page(k) for k in PAGES]
    p = page(key)
    doc, _ = gen.build(p, policy(market), country, pages, "https://www.ilmakiage.com/faq")
    rows = feed.rows_for(p, gen._gtin_index(pages))
    pg = page_gaps(Ctx(page=p, siblings=[q for q in pages if q.product == p.product], doc=doc, rows=rows), FIELDS, DOCS)
    return {g.field: g for g in pg.gaps}, pg


def test_classic_us_before_and_after():
    g, _ = gaps_for("wult-classic-us", "US")
    assert g["ProductGroup"].status == "present"
    assert g["variant url"].status == "inconsistent"  # markup ?shade= vs the page's own shade URLs
    assert g["AggregateRating"].status == "missing" and g["AggregateRating"].after == "present"
    assert g["MerchantReturnPolicy"].status == "missing" and g["MerchantReturnPolicy"].after == "present"
    assert "organisation-level ShippingService" in g["OfferShippingDetails"].evidence
    assert g["Offer.availability"].status == "present"
    assert g["color / shade"].status == "missing" and g["color / shade"].after == "missing"
    assert g["product_detail: skin type"].status == "missing"
    assert g["question_and_answer"].after == "present"
    assert g["rating and review count across markets"].status == "inconsistent"
    assert "DE: 4.5" in g["rating and review count across markets"].evidence


def test_classic_uk_markup_gaps_closed_by_generation():
    g, _ = gaps_for("wult-classic-uk", "UK", "GB")
    for f in ("ProductGroup", "name", "image", "variant sku / gtin", "Offer", "Offer.price + priceCurrency"):
        assert g[f].status == "missing" and g[f].after == "present", f
    assert g["gtin"].status == "missing" and g["gtin"].after == "present"


def test_after_party_inconsistent_coverage_and_missing_links():
    g, _ = gaps_for("after-party-us", "US")
    assert g["finish / coverage stated the same everywhere on the page"].status == "inconsistent"
    assert g["link (per shade)"].status == "missing" and g["link (per shade)"].after == "missing"
    assert g["rating and review count across markets"].status == "n/a"


def test_glow_finish_inconsistent():
    g, _ = gaps_for("wult-glow-us", "US")
    assert "Radiant dewy" in g["finish / coverage stated the same everywhere on the page"].evidence


def test_availability_mismatch_is_inconsistent():
    p = page("wult-classic-us").model_copy(deep=True)
    p.existing.nodes[[i for i, n in enumerate(p.existing.nodes) if n.get("@type") == "ProductGroup"][0]][
        "hasVariant"][0]["offers"]["availability"] = "https://schema.org/OutOfStock"
    pg = page_gaps(Ctx(page=p, siblings=[p], doc=None, rows=[]), FIELDS, DOCS)
    g = {x.field: x for x in pg.gaps}
    assert g["Offer.availability"].status == "inconsistent"
    assert "differ for 1 of 50 shades: 212-66010: markup OutOfStock, page in stock" in g["Offer.availability"].evidence


def test_dead_page_all_missing_and_headline_counts_live_only():
    g, dead = gaps_for("wult-glow-uk", "UK", "GB")
    assert all(x.status == "missing" and x.evidence.startswith("page not live") for x in g.values())
    _, live = gaps_for("wult-classic-uk", "UK", "GB")
    h = headline([dead, live])
    assert h["cells"] == 1
    assert h["required"] == sum(1 for f in FIELDS if f["level"] == "required")
    assert h["present_after"] > h["present_before"]


def test_ucp_checklist_flags_subscriptions_and_tbyb():
    pages = [page(k) for k in PAGES]
    cl = ucp.build(pages, {m: policy(m) for m in ("US", "UK", "DE")},
                   {m: {"faq": f"https://www.ilmakiage.com/{m.lower()}/faq"} for m in ("US", "UK", "DE")})
    checks = {c.item: c for _, cs in cl.sections for c in cs}
    assert checks["Subscriptions (recurring billing)"].status == "not eligible"
    assert checks["US: Try Before You Buy"].status == "confirm with Google"
    assert checks["UK: is TBYB offered here?"].status == "todo"
    assert checks["Customer support contact"].status == "ok"
    assert checks["Non-new / final sale"].status == "check"  # international US orders are final sale
    md = ucp.markdown(cl, "2026-12-03T00:00:00Z")
    assert md.startswith("# UCP readiness checklist") and "[!] **Subscriptions" in md


# --- crawl guard -----------------------------------------------------------------------------------

class FakeReq:
    def __init__(self, method="GET", url="https://www.ilmakiage.com/x", nav=False, rtype="document"):
        self.method, self.url, self._nav, self.resource_type = method, url, nav, rtype
        self.frame = type("F", (), {"parent_frame": None})()

    def is_navigation_request(self):
        return self._nav


class FakeRoute:
    def __init__(self):
        self.calls = []

    def fulfill(self, **kw):
        self.calls.append(("fulfill", kw))

    def abort(self, reason=None):
        self.calls.append(("abort", reason))

    def continue_(self):
        self.calls.append(("continue", None))


def guard():
    f = Fetcher("https://www.ilmakiage.com")
    f.robots = type("R", (), {"allowed": lambda self, u: "/checkout" not in u})()
    return f


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_non_get_never_leaves_the_browser(method):
    f, r = guard(), FakeRoute()
    f._guard(r, FakeReq(method=method))
    assert r.calls == [("fulfill", {"status": 204, "body": ""})]
    assert f.blocked == [f"{method} https://www.ilmakiage.com/x"]


def test_only_first_navigation_and_robots_and_images():
    f = guard()
    r1, r2, r3, r4 = FakeRoute(), FakeRoute(), FakeRoute(), FakeRoute()
    f._guard(r1, FakeReq(nav=True))
    f._guard(r2, FakeReq(nav=True, url="https://www.ilmakiage.com/geo-redirect"))
    f._guard(r3, FakeReq(url="https://www.ilmakiage.com/checkout/x", rtype="xhr"))
    f._guard(r4, FakeReq(url="https://media.ilmakiage.com/a.jpg", rtype="image"))
    assert r1.calls == [("continue", None)]
    assert r2.calls[0][0] == "fulfill"
    assert r3.calls == [("abort", "blockedbyclient")]
    assert r4.calls == [("abort", "blockedbyclient")]


def test_rate_limit_never_below_two_seconds():
    assert Fetcher("https://x.test", interval=0.1).limiter.interval == 2.0
    lim = RateLimiter(0.2)
    lim.wait()
    t = time.monotonic()
    lim.wait()
    assert time.monotonic() - t >= 0.19


def test_robots_unreachable_means_nothing_is_fetched(monkeypatch):
    import requests

    def boom(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(requests, "get", boom)
    r = Robots("https://www.ilmakiage.com", RateLimiter(0))
    assert not r.allowed("https://www.ilmakiage.com/anything")


def test_robots_rules_and_user_agent(monkeypatch):
    import requests
    seen = {}

    class Resp:
        status_code, text = 200, "User-agent: *\nDisallow: /checkout\n"

    def fake_get(url, headers, timeout):
        seen.update(url=url, ua=headers["User-Agent"])
        return Resp()
    monkeypatch.setattr(requests, "get", fake_get)
    r = Robots("https://www.ilmakiage.com", RateLimiter(0))
    assert seen == {"url": "https://www.ilmakiage.com/robots.txt", "ua": USER_AGENT}
    assert r.allowed("https://www.ilmakiage.com/im212-600000-woke-up-like-this")
    assert not r.allowed("https://www.ilmakiage.com/checkout/cart")
    assert USER_AGENT == "IL-MAKIAGE-CatalogueKit/1.0"


# --- end to end, offline ---------------------------------------------------------------------------

def test_offline_run_writes_every_output(tmp_path):
    from kit.pipeline import run

    snaps = tmp_path / "snaps"
    snaps.mkdir()
    for key in ["wult-classic-us", "wult-glow-us", "after-party-us", "wult-classic-uk", "wult-classic-de", "faq-us", "faq-uk", "faq-de"]:
        shutil.copy(FIX / f"{key}.html", snaps / f"{key}.html")
        (snaps / f"{key}.meta.json").write_text(json.dumps({"status": 200, "fetched_at": "2026-12-03T20:35:00Z"}))
    for key in ["wult-glow-uk", "wult-glow-de", "after-party-uk", "after-party-de"]:
        shutil.copy(FIX / "wult-glow-uk.html", snaps / f"{key}.html")
        (snaps / f"{key}.meta.json").write_text(json.dumps({"status": 404}))
    out, rep = tmp_path / "out", tmp_path / "report"
    data = run(offline=snaps, out=out, report_dir=rep)
    assert sum(1 for c in data["cells"] if c["page"].ok) == 5
    for f in ["jsonld/wult-classic-us.json", "jsonld/wult-classic-us.todo.json", "jsonld/after-party-us.json",
              "feed/supplemental.tsv", "feed/supplemental-us.tsv", "feed/supplemental-uk.tsv", "feed/supplemental-de.tsv",
              "feed/supplemental.sources.tsv", "feed/ucp_checklist.md"]:
        assert (out / f).exists(), f
    assert not (out / "jsonld" / "wult-glow-uk.json").exists()
    html = (rep / "index.html").read_text()
    h = data["headline"]
    assert f"{h['present_before']}<span class=\"of\"> of {h['required']}</span>" in html
    assert html.count('class="copy"') == 10  # before + after for each of the 5 live pages
    assert "#e8317c" in html and "Oswald" in html and "Inter" in html
    summary = json.loads((rep / "data.json").read_text())
    assert len(summary["cells"]) == 9
