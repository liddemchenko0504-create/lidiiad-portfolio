"""R14–R17 (sitewide) against saved HTML fixtures and saved robots.txt/sitemaps."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from gate.fetcher import Http, RateLimiter, Robots, collect_site_data
from gate.models import SiteData, SitemapInfo
from tests.conftest import BASE, FIX

QUIZ = dict(id="quiz-us", url=f"{BASE}/powermatch-2-0-quiz-TBYB", type="quiz", market="US", label="Quiz US")


def pdp(load, market, fixture="pdp_good.html"):
    prefix = "" if market == "US" else f"/{market.lower()}"
    return load(fixture, id=f"pdp-classic-{market.lower()}", url=f"{BASE}{prefix}/im212-600000-woke-up-like-this",
                type="pdp", market=market, group="pdp-wult-classic", label=f"WULT Classic {market}")


# --- R14 ----------------------------------------------------------------------------------------
def test_r14_pass_same_counts(load, run_rule):
    r = run_rule("R14", others=[pdp(load, "US"), pdp(load, "UK")])
    assert r.status == "pass" and r.page_id == "_site"


def test_r14_warn_different_counts_and_claim(load, run_rule):
    home = load("home_de.html", id="home-us", url=f"{BASE}/", type="home", market="US")
    r = run_rule("R14", others=[pdp(load, "US"), pdp(load, "UK"), pdp(load, "DE", "pdp_bad.html"), home])
    assert r.status == "warn"
    assert "WULT Classic: US 1,236,670 · UK 1,236,670 · DE 852,134" in r.evidence
    assert "Homepage claims “over 1 million 5-star reviews”" in r.evidence


def test_r14_na_single_market(load, run_rule):
    assert run_rule("R14", others=[pdp(load, "US")]).status == "na"


# --- R15 ----------------------------------------------------------------------------------------
def test_r15_fail_no_explainer(load, run_rule):
    quiz = load("quiz.html", **QUIZ)
    good_pdp = pdp(load, "US")  # links to the quiz from the nav, but is not a shade-finder page
    r = run_rule("R15", others=[quiz, good_pdp])
    assert r.status == "fail"
    assert r.evidence.startswith("Quiz robots = NOINDEX,NOFOLLOW (allowed), but none of the 2 pages")


def test_r15_pass_with_shade_finder(load, run_rule):
    quiz = load("quiz.html", **QUIZ)
    guide = load("guide_shadefinder.html", id="shade-finder", url=f"{BASE}/shade-finder/", type="guide",
                 label="Shade finder")
    r = run_rule("R15", others=[quiz, guide])
    assert r.status == "pass" and "Shade finder" in r.evidence


def test_r15_fail_when_explainer_is_noindex(load, run_rule):
    quiz = load("quiz.html", **QUIZ)
    guide = load("guide_shadefinder.html", id="shade-finder", url=f"{BASE}/shade-finder/", type="guide")
    guide.robots = "NOINDEX,FOLLOW"
    assert run_rule("R15", others=[quiz, guide]).status == "fail"


def test_r15_na_without_quiz(load, run_rule):
    assert run_rule("R15", others=[pdp(load, "US")]).status == "na"


# --- R16 ----------------------------------------------------------------------------------------
def offline_site() -> SiteData:
    http = Http(RateLimiter(0), offline_dir=FIX)
    robots = Robots(BASE, http)
    return collect_site_data(BASE, http, robots)


def test_r16_collects_sitemaps_offline():
    site = offline_site()
    assert site.robots_sitemaps == [f"{BASE}/looks/sitemap-index.xml"]
    kinds = [s.kind for s in site.sitemaps]
    assert kinds == ["sitemapindex", "urlset", "urlset"]
    assert site.sitemap_xml_status == 404


def test_r16_fail_stale_and_missing_sitemap_xml(run_rule):
    r = run_rule("R16", site=offline_site())
    assert r.status == "fail"
    assert "robots.txt lists /looks/sitemap-index.xml" in r.evidence
    assert "2 child sitemaps" in r.evidence
    assert "newest lastmod 2020-08-27" in r.evidence
    assert "/sitemap.xml returns 404" in r.evidence


def test_r16_pass_fresh(run_rule):
    today = datetime.now(timezone.utc).date().isoformat()
    site = SiteData(base_url=BASE, robots_txt_status=200, robots_sitemaps=[f"{BASE}/sitemap.xml"],
                    sitemaps=[SitemapInfo(url=f"{BASE}/sitemap.xml", status_code=200, kind="urlset",
                                          lastmods=[today])],
                    sitemap_xml_status=200)
    assert run_rule("R16", site=site).status == "pass"


def test_r16_fail_fresh_but_sitemap_xml_404(run_rule):
    today = datetime.now(timezone.utc).date().isoformat()
    site = SiteData(base_url=BASE, robots_txt_status=200, robots_sitemaps=[f"{BASE}/s.xml"],
                    sitemaps=[SitemapInfo(url=f"{BASE}/s.xml", status_code=200, kind="urlset", lastmods=[today])],
                    sitemap_xml_status=404)
    r = run_rule("R16", site=site)
    assert r.status == "fail" and r.evidence.endswith("/sitemap.xml returns 404.")


# --- R17 ----------------------------------------------------------------------------------------
def test_r17_pass_consistent(load, run_rule):
    assert run_rule("R17", others=[pdp(load, "US"), pdp(load, "UK")]).status == "pass"


def test_r17_fail_inconsistent_targets_and_invalid_code(load, run_rule):
    home = load("home_de.html", id="home-us", url=f"{BASE}/", type="home", market="US", label="Home US")
    others = [load("pdp_good.html", id=f"p{i}", url=f"{BASE}/p{i}", type="pdp") for i in range(2)]
    for p in others:  # other templates send en-ca to the Canadian domain
        p.hreflang = p.hreflang + [("en-ca", f"https://www.ilmakiageca.com/p")]
    bad = load("pdp_bad.html", id="ap", url=f"{BASE}/face/foundation-bff/212-88105-after-party", type="pdp")
    r = run_rule("R17", others=[home, *others, bad])
    assert r.status == "fail"
    assert "Home US: en-ca → ilmakiage.com/ while other pages use ilmakiageca.com/" in r.evidence
    assert "“jp-jp” is not a valid language code" in r.evidence
