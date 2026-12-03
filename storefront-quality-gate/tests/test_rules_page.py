"""R01–R13 against saved HTML fixtures."""
from __future__ import annotations

from tests.conftest import BASE

PDP = dict(id="pdp-classic-us", url=f"{BASE}/im212-600000-woke-up-like-this", type="pdp", market="US",
           group="pdp-wult-classic")
PDP_UK = dict(id="pdp-classic-uk", url=f"{BASE}/uk/im212-600000-woke-up-like-this", type="pdp", market="UK",
              group="pdp-wult-classic")
PDP_AP = dict(id="pdp-afterparty-us", url=f"{BASE}/face/foundation-bff/212-88105-after-party", type="pdp",
              market="US")
CAT = dict(id="cat-us", url=f"{BASE}/face/foundation-bff", type="category", market="US")
CAT_UK = dict(id="cat-uk", url=f"{BASE}/uk/face/foundation-bff", type="category", market="UK")


# --- extraction sanity -------------------------------------------------------------------------
def test_extraction_reads_everything(load):
    p = load("pdp_good.html", **PDP)
    assert p.status_code == 200 and p.final_url == PDP["url"]
    assert p.title == "Woke Up Like This Foundation | IL MAKIAGE"
    assert p.robots == "INDEX,FOLLOW"
    assert p.canonical == PDP["url"]
    assert [h.text for h in p.h1s] == ["Woke Up Like This Flawless Base Foundation"]
    assert ("en-gb", f"{BASE}/uk/im212-600000-woke-up-like-this") in p.hreflang
    assert p.og_site_name == "IL MAKIAGE" and p.html_lang == "en"
    assert p.jsonld_types == ["Organization", "ItemPage/WebPage", "BreadcrumbList", "ProductGroup"]
    assert p.aggregate_rating["reviewCount"] == "1236670"
    assert p.breadcrumb_schema == ["Home", "Face", "Foundation", "Woke Up Like This"]
    assert p.breadcrumb_visible == ["Home", "Face", "Foundation", "Woke Up Like This"]
    assert p.reviews_visible == 1236670
    assert (p.images_total, p.images_no_alt) == (3, 0)
    assert p.quiz_links == [f"{BASE}/powermatch-2-0-quiz-TBYB"]
    assert p.word_count > 20


def test_hidden_h1_and_german_number_format(load):
    p = load("pdp_bad.html", **PDP_AP)
    assert [(h.text, h.visible) for h in p.h1s] == [
        ("Woke Up Like This Flawless Base Foundation", True), ("What is encore box?", False)]
    assert p.reviews_visible == 852134
    assert (p.images_total, p.images_no_alt) == (4, 2)


# --- R01 ----------------------------------------------------------------------------------------
def test_r01_pass_single_h1(load, run_rule):
    r = run_rule("R01", load("pdp_good.html", **PDP))
    assert r.status == "pass" and r.evidence.startswith("1 H1:")


def test_r01_fail_two_h1s(load, run_rule):
    r = run_rule("R01", load("pdp_bad.html", **PDP_AP))
    assert r.status == "fail"
    assert r.evidence.startswith("2 H1s:") and "What is encore box?" in r.evidence and "(hidden)" in r.evidence


def test_r01_fail_no_h1(load, run_rule):
    r = run_rule("R01", load("home_de.html", id="home-de", url=f"{BASE}/de/", type="home", market="DE"))
    assert (r.status, r.evidence) == ("fail", "No H1")


def test_r01_fail_only_hidden_h1(load, run_rule):
    r = run_rule("R01", load("story_hidden_h1.html", id="story-us", url=f"{BASE}/ourstory", type="info"))
    assert r.status == "fail" and "hidden" in r.evidence and "no H1 of its own" in r.evidence


# --- R02 ----------------------------------------------------------------------------------------
def test_r02_pass_index_follow(load, run_rule):
    assert run_rule("R02", load("pdp_good.html", **PDP)).evidence == "robots=INDEX,FOLLOW"


def test_r02_pass_no_robots_meta(load, run_rule):
    r = run_rule("R02", load("home_de.html", id="home-de", url=f"{BASE}/de/", type="home", market="DE"))
    assert (r.status, r.evidence) == ("pass", "robots=(none, defaults to index)")


def test_r02_fail_noindex(load, run_rule):
    r = run_rule("R02", load("category_bad.html", **CAT_UK))
    assert (r.status, r.evidence) == ("fail", "robots=NOINDEX,FOLLOW")


def test_r02_fail_x_robots_header(load, run_rule):
    r = run_rule("R02", load("pdp_good.html", headers={"x-robots-tag": "noindex"}, **PDP))
    assert r.status == "fail" and "X-Robots-Tag=noindex" in r.evidence


def test_r02_fail_http_error(load, run_rule):
    r = run_rule("R02", load("pdp_good.html", status=404, **PDP))
    assert (r.status, r.evidence) == ("fail", "HTTP 404")


def test_r02_na_for_quiz(load, run_rule):
    r = run_rule("R02", load("quiz.html", id="quiz-us", url=f"{BASE}/powermatch-2-0-quiz-TBYB", type="quiz"))
    assert r.status == "na"


def test_other_rules_na_when_page_did_not_load(load, run_rule):
    r = run_rule("R01", load("pdp_good.html", status=500, **PDP))
    assert r.status == "na" and "HTTP 500" in r.evidence


# --- R03 ----------------------------------------------------------------------------------------
def test_r03_pass_self(load, run_rule):
    assert run_rule("R03", load("pdp_good.html", **PDP)).status == "pass"


def test_r03_warn_trailing_slash(load, run_rule):
    r = run_rule("R03", load("story_hidden_h1.html", id="story-us", url=f"{BASE}/ourstory", type="info"))
    assert r.status == "warn" and "trailing slash" in r.evidence


def test_r03_fail_other_url(load, run_rule):
    r = run_rule("R03", load("pdp_bad.html", **PDP_AP))
    assert r.status == "fail" and "(a different URL from the page)" in r.evidence


def test_r03_fail_missing(load, run_rule):
    r = run_rule("R03", load("quiz.html", id="quiz-us", url=f"{BASE}/powermatch-2-0-quiz-TBYB", type="quiz"))
    assert (r.status, r.evidence) == ("fail", "No canonical tag")


# --- R04 ----------------------------------------------------------------------------------------
def test_r04_pass(load, run_rule):
    assert run_rule("R04", load("pdp_good.html", **PDP)).evidence == 'og:site_name="IL MAKIAGE"'


def test_r04_fail_store_view(load, run_rule):
    r = run_rule("R04", load("category_bad.html", **CAT_UK))
    assert (r.status, r.evidence) == ("fail", 'og:site_name="Default Store View"')


def test_r04_fail_missing(load, run_rule):
    r = run_rule("R04", load("home_de.html", id="home-de", url=f"{BASE}/de/", type="home", market="DE"))
    assert (r.status, r.evidence) == ("fail", "og:site_name=(missing)")


# --- R05 ----------------------------------------------------------------------------------------
def test_r05_pass_own_description(load, run_rule):
    r = run_rule("R05", load("pdp_good.html", **PDP))
    assert r.status == "pass" and r.evidence.startswith('"Lightweight foundation')


def test_r05_fail_tagline(load, run_rule):
    r = run_rule("R05", load("quiz.html", id="quiz-us", url=f"{BASE}/powermatch-2-0-quiz-TBYB", type="quiz"))
    assert r.status == "fail" and r.evidence.startswith('"High-standards makeup')


def test_r05_german_tagline_translation_passes(load, run_rule):
    # As in the prototype: the German home page's translated tagline is accepted.
    r = run_rule("R05", load("home_de.html", id="home-de", url=f"{BASE}/de/", type="home", market="DE"))
    assert r.status == "pass"


def test_r05_flags_english_text_on_de_store(load, run_rule):
    r = run_rule("R05", load("pdp_good.html", id="pdp-classic-de", url=f"{BASE}/de/im212-600000-woke-up-like-this",
                             type="pdp", market="DE"))
    assert "(English text on the German store)" in r.evidence


# --- R06 ----------------------------------------------------------------------------------------
def test_r06_pass_german(load, run_rule):
    r = run_rule("R06", load("de_good.html", id="pdp-classic-de", url=f"{BASE}/de/im212-600000-woke-up-like-this",
                             type="pdp", market="DE", group="pdp-wult-classic"))
    assert r.status == "pass"


def test_r06_fail_lang_en(load, run_rule):
    r = run_rule("R06", load("home_de.html", id="home-de", url=f"{BASE}/de/", type="home", market="DE"))
    assert r.status == "fail"
    assert r.evidence == 'title="IL MAKIAGE | Make-up & Beauty Produkte mit hohen Ansprüchen" · html lang="en"'


def test_r06_fail_untranslated_title(load, run_rule):
    us = load("pdp_good.html", **PDP)
    de = load("pdp_good.html", id="pdp-classic-de", url=f"{BASE}/de/im212-600000-woke-up-like-this",
              type="pdp", market="DE", group="pdp-wult-classic")
    r = run_rule("R06", de, others=[us])
    assert r.status == "fail"
    assert r.evidence == ('title="Woke Up Like This Foundation | IL MAKIAGE" · English meta description and H1'
                          ' · html lang="en"')


def test_r06_na_outside_de(load, run_rule):
    assert run_rule("R06", load("pdp_good.html", **PDP)).status == "na"


# --- R07 ----------------------------------------------------------------------------------------
def test_r07_pass(load, run_rule):
    assert run_rule("R07", load("pdp_good.html", **PDP)).status == "pass"


def test_r07_fail_country_param_and_bad_code(load, run_rule):
    r = run_rule("R07", load("pdp_bad.html", **PDP_AP))
    assert r.status == "fail"
    assert r.evidence == ("3 problem tags, e.g. de-at → /de/212-88105-after-party?country=AT; "
                          "en-ie → /eu/212-88105-after-party?country=IE")


def test_r07_na_without_hreflang(load, run_rule):
    r = run_rule("R07", load("quiz.html", id="quiz-us", url=f"{BASE}/powermatch-2-0-quiz-TBYB", type="quiz"))
    assert r.status == "na"


# --- R08 ----------------------------------------------------------------------------------------
def test_r08_pass_productgroup(load, run_rule):
    assert run_rule("R08", load("pdp_good.html", **PDP)).status == "pass"


def test_r08_pass_product(load, run_rule):
    assert run_rule("R08", load("pdp_rating_mismatch.html", **PDP)).status == "pass"


def test_r08_fail_mentions_other_market(load, run_rule):
    us = load("pdp_good.html", **PDP)
    uk = load("pdp_bad.html", **PDP_UK)
    r = run_rule("R08", uk, others=[us])
    assert (r.status, r.evidence) == ("fail", "JSON-LD types: Organization (the US page has ProductGroup)")


def test_r08_na_on_category(load, run_rule):
    assert run_rule("R08", load("category_good.html", **CAT)).status == "na"


# --- R09 ----------------------------------------------------------------------------------------
def test_r09_pass_matching_count(load, run_rule):
    r = run_rule("R09", load("pdp_good.html", **PDP))
    assert r.status == "pass" and "1,236,670" in r.evidence


def test_r09_fail_missing(load, run_rule):
    r = run_rule("R09", load("pdp_bad.html", **PDP_AP))
    assert (r.status, r.evidence) == ("fail", "No AggregateRating; page shows 852,134 reviews")


def test_r09_fail_mismatch(load, run_rule):
    r = run_rule("R09", load("pdp_rating_mismatch.html", **PDP))
    assert r.status == "fail" and "7,000" in r.evidence and "7,383" in r.evidence


def test_r09_warn_small_difference(load, run_rule):
    p = load("pdp_good.html", **PDP)
    p.reviews_visible = 1_236_000  # schema says 1,236,670: 0.05% off, within the 1% tolerance
    assert run_rule("R09", p).status == "warn"


# --- R10 ----------------------------------------------------------------------------------------
def test_r10_pass(load, run_rule):
    r = run_rule("R10", load("pdp_good.html", **PDP))
    assert (r.status, r.evidence) == ("pass", "Visible breadcrumb: Home › Face › Foundation › Woke Up Like This")


def test_r10_fail_no_category(load, run_rule):
    r = run_rule("R10", load("pdp_bad.html", **PDP_AP))
    assert (r.status, r.evidence) == ("fail", "Visible breadcrumb: Home › Woke Up Like This")


def test_r10_pass_visible_ok_schema_missing_is_noted(load, run_rule):
    r = run_rule("R10", load("pdp_rating_mismatch.html", **PDP))
    assert r.status == "pass" and r.evidence.endswith("no BreadcrumbList in JSON-LD")


def test_h1_with_line_break_keeps_the_space(browser):
    from gate.extract import EXTRACT_JS
    page = browser.new_page()
    page.set_content("<h1>Stop<br>shade-guessing</h1>")
    assert page.evaluate(EXTRACT_JS, ["quiz"])["h1s"][0]["text"] == "Stop shade-guessing"
    page.close()


# --- R11 ----------------------------------------------------------------------------------------
def test_r11_pass(load, run_rule):
    assert run_rule("R11", load("category_good.html", **CAT)).status == "pass"


def test_r11_fail(load, run_rule):
    r = run_rule("R11", load("category_bad.html", **CAT_UK))
    assert (r.status, r.evidence) == ("fail", "JSON-LD types: Organization")


def test_r11_warn_partial(load, run_rule):
    p = load("category_good.html", **CAT)
    p.jsonld_types = ["BreadcrumbList"]
    r = run_rule("R11", p)
    assert r.status == "warn" and "missing ItemList" in r.evidence


# --- R12 ----------------------------------------------------------------------------------------
def test_r12_pass(load, run_rule):
    p = load("category_good.html", **CAT)
    assert p.word_count >= 400
    assert run_rule("R12", p).status == "pass"


def test_r12_fail(load, run_rule):
    r = run_rule("R12", load("category_bad.html", **CAT_UK))
    assert r.status == "fail" and r.evidence.endswith("words of visible text (incl. navigation and footer)")


def test_r12_hidden_text_not_counted(load):
    p = load("category_bad.html", **CAT_UK)
    assert p.word_count < 20  # the hidden modal's words are not visible text


# --- R13 ----------------------------------------------------------------------------------------
def test_r13_pass(load, run_rule):
    r = run_rule("R13", load("pdp_good.html", **PDP))
    assert (r.status, r.evidence) == ("pass", "0 of 3 images without alt")


def test_r13_warn_below_90_percent(load, run_rule):
    r = run_rule("R13", load("pdp_bad.html", **PDP_AP))
    assert (r.status, r.evidence) == ("warn", "2 of 4 images without alt")
