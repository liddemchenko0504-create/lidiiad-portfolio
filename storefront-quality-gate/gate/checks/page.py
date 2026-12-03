"""Per-page rules R01–R13. Evidence strings follow the prototype (reference/gate.html)."""
from __future__ import annotations

from urllib.parse import urlsplit

from gate.checks import check
from gate.checks.util import (
    fmt_int, lang_score, norm_text, query_params, quote, short_target, strip_url, valid_hreflang,
)
from gate.models import FAIL, NA, PASS, WARN, Context, PageData, Result

ROBOTS_DISALLOWED = "Disallowed by robots.txt"


def _h1_short(t: str, n: int = 45) -> str:
    t = " ".join(t.split())
    return t[:n]


# R01 ------------------------------------------------------------------------
@check("one_h1")
def one_h1(page: PageData, params: dict, ctx: Context) -> Result:
    h1s = [h for h in page.h1s if h.text.strip()]
    visible = [h for h in h1s if h.visible]
    if not h1s:
        return FAIL("No H1")
    if len(h1s) == 1 and not visible:
        return FAIL(f"Only H1 is the hidden {quote(h1s[0].text)} modal; the page has no H1 of its own")
    if len(h1s) == 1:
        return PASS(f"1 H1: {quote(h1s[0].text)}")
    shown = ", ".join(quote(_h1_short(h.text)) + ("" if h.visible else " (hidden)") for h in h1s[:4])
    return FAIL(f"{len(h1s)} H1s: {shown}")


# R02 ------------------------------------------------------------------------
@check("indexable", handles_errors=True)
def indexable(page: PageData, params: dict, ctx: Context) -> Result:
    if page.error == ROBOTS_DISALLOWED:
        return NA("Not crawled: disallowed by robots.txt")
    if page.error:
        return FAIL(f"Page could not be loaded: {page.error}")
    if page.status_code and page.status_code >= 400:
        return FAIL(f"HTTP {page.status_code}")
    directives = ",".join(x for x in (page.robots, page.x_robots_tag) if x).lower()
    shown = []
    if page.robots:
        shown.append(f"robots={page.robots}")
    if page.x_robots_tag:
        shown.append(f"X-Robots-Tag={page.x_robots_tag}")
    if "noindex" in directives or "none" in [d.strip() for d in directives.split(",")]:
        return FAIL(" · ".join(shown))
    return PASS(" · ".join(shown) if shown else "robots=(none, defaults to index)")


# R03 ------------------------------------------------------------------------
@check("self_canonical")
def self_canonical(page: PageData, params: dict, ctx: Context) -> Result:
    if not page.canonical:
        return FAIL("No canonical tag")
    url = page.final_url or page.spec.url
    can, me = strip_url(page.canonical), strip_url(url)
    if can == me:
        return PASS(f"canonical={page.canonical}")
    if can.rstrip("/") == me.rstrip("/"):
        return WARN(f"canonical={page.canonical} (trailing slash differs from the page URL)")
    return FAIL(f"canonical={page.canonical} (a different URL from the page)")


# R04 ------------------------------------------------------------------------
@check("og_site_name")
def og_site_name(page: PageData, params: dict, ctx: Context) -> Result:
    expected = params.get("expected") or ctx.settings.get("brand", "IL MAKIAGE")
    if page.og_site_name is None:
        return FAIL("og:site_name=(missing)")
    ev = f"og:site_name=\"{page.og_site_name}\""
    return PASS(ev) if page.og_site_name.strip() == expected else FAIL(ev)


# R05 ------------------------------------------------------------------------
@check("meta_description_not_tagline")
def meta_description_not_tagline(page: PageData, params: dict, ctx: Context) -> Result:
    desc = (page.meta_description or "").strip()
    if not desc:
        return FAIL("No meta description")
    nd = norm_text(desc)
    note = ""
    if page.spec.market == "DE":
        de, en = lang_score(desc)
        if en > de and en >= 2:
            note = " (English text on the German store)"
    for tagline in params.get("taglines", []):
        nt = norm_text(tagline)
        if nt and (nd.startswith(nt[:60]) or nt.startswith(nd[:60])):
            return FAIL(quote(desc) + note)
    if len(desc) < params.get("min_length", 0):
        return WARN(f"{quote(desc)} ({len(desc)} characters)")
    return PASS(quote(desc) + note)


# R06 ------------------------------------------------------------------------
@check("de_localized")
def de_localized(page: PageData, params: dict, ctx: Context) -> Result:
    lang = (page.html_lang or "").strip()
    lang_ok = lang.lower().startswith("de")
    de, en = lang_score(page.title)
    # A title identical to the same template in another market is untranslated.
    same_as_other = any(
        o.title and page.title and o.title.strip() == page.title.strip() and o.spec.market != "DE"
        for o in ctx.same_group(page)
    )
    title_ok = bool(page.title) and not same_as_other and (de > 0 or en == 0)
    if lang_ok and title_ok:
        return PASS(f"title=\"{page.title}\" · html lang=\"{lang}\"")
    parts = [f"title=\"{page.title or ''}\""]
    if not title_ok:
        extra = []
        dd, de_en = lang_score(page.meta_description)
        if de_en > dd and de_en >= 2:
            extra.append("meta description")
        if page.h1s and any(o.h1s and o.h1s[0].text == page.h1s[0].text for o in ctx.same_group(page)):
            extra.append("H1")
        if extra:
            parts.append("English " + " and ".join(extra))
    parts.append(f"html lang=\"{lang or '(missing)'}\"")
    return FAIL(" · ".join(parts))


# R07 ------------------------------------------------------------------------
@check("hreflang_clean")
def hreflang_clean(page: PageData, params: dict, ctx: Context) -> Result:
    if not page.hreflang:
        return NA("No hreflang tags")
    forbidden = set(params.get("forbidden_params", ["country"]))
    host = urlsplit(ctx.site.base_url).netloc if ctx.site else None
    problems: list[str] = []
    targets: dict[str, set[str]] = {}
    for code, href in page.hreflang:
        targets.setdefault(code.lower(), set()).add(strip_url(href) + "?" + urlsplit(href).query)
        if forbidden & set(query_params(href)):
            problems.append(f"{code} → {short_target(href, host)}")
        elif not valid_hreflang(code):
            problems.append(f"\"{code}\" is not a valid code")
    for code, hrefs in targets.items():
        if len(hrefs) > 1:
            problems.append(f"{code} has {len(hrefs)} different URLs")
    if not problems:
        return PASS(f"{len(page.hreflang)} hreflang tags, all clean")
    word = "tag" if len(problems) == 1 else "tags"
    return FAIL(f"{len(problems)} problem {word}, e.g. " + "; ".join(problems[:2]))


# R08 ------------------------------------------------------------------------
PRODUCT_TYPES = {"Product", "ProductGroup"}


def _types_str(page: PageData) -> str:
    return ", ".join(page.jsonld_types) if page.jsonld_types else "(none)"


@check("product_schema")
def product_schema(page: PageData, params: dict, ctx: Context) -> Result:
    if page.type_set() & PRODUCT_TYPES:
        return PASS(f"JSON-LD types: {_types_str(page)}")
    note = ""
    for other in ctx.same_group(page):
        found = other.type_set() & PRODUCT_TYPES
        if found:
            note = f" (the {other.spec.market} page has {sorted(found)[-1]})"
            break
    return FAIL(f"JSON-LD types: {_types_str(page)}{note}")


# R09 ------------------------------------------------------------------------
@check("aggregate_rating")
def aggregate_rating(page: PageData, params: dict, ctx: Context) -> Result:
    shown = (f"page shows {fmt_int(page.reviews_visible)} reviews"
             if page.reviews_visible is not None else "no review count visible on the page")
    ar = page.aggregate_rating
    if not ar:
        return FAIL(f"No AggregateRating; {shown}")
    count = ar.get("reviewCount") or ar.get("ratingCount")
    try:
        count = int(str(count).replace(",", "")) if count is not None else None
    except ValueError:
        count = None
    head = f"AggregateRating {ar.get('ratingValue', '?')} from {fmt_int(count)} reviews"
    if count is None:
        return FAIL(f"{head}: no reviewCount/ratingCount; {shown}")
    if page.reviews_visible is None:
        return WARN(f"{head}; {shown}")
    diff = abs(count - page.reviews_visible)
    if diff == 0:
        return PASS(f"{head}, matching the page")
    if diff <= params.get("warn_tolerance", 0.01) * max(page.reviews_visible, 1):
        return WARN(f"{head}; {shown} (off by {fmt_int(diff)})")
    return FAIL(f"{head}; {shown}")


# R10 ------------------------------------------------------------------------
@check("pdp_breadcrumb_category")
def pdp_breadcrumb_category(page: PageData, params: dict, ctx: Context) -> Result:
    vis = [b for b in page.breadcrumb_visible if b.strip()]
    schema = [b for b in page.breadcrumb_schema if b.strip()]
    # Home › Category › Product: at least three crumbs means a category sits between home and product.
    def has_category(items: list[str]) -> bool:
        return len(items) >= 3
    if not vis and not schema:
        return FAIL("No visible breadcrumb and no BreadcrumbList")
    if vis:
        ev = "Visible breadcrumb: " + " › ".join(vis)
        if not has_category(vis):
            return FAIL(ev)
        # As in the prototype, the visible breadcrumb decides; a missing or shorter schema is noted.
        if not has_category(schema):
            ev += " · BreadcrumbList: " + " › ".join(schema) if schema else " · no BreadcrumbList in JSON-LD"
        return PASS(ev)
    ev = "No visible breadcrumb · BreadcrumbList: " + " › ".join(schema)
    return FAIL(ev)


# R11 ------------------------------------------------------------------------
@check("category_schema")
def category_schema(page: PageData, params: dict, ctx: Context) -> Result:
    required = params.get("required", ["BreadcrumbList", "ItemList"])
    have = page.type_set()
    missing = [t for t in required if t not in have]
    ev = f"JSON-LD types: {_types_str(page)}"
    if not missing:
        return PASS(ev)
    if len(missing) < len(required):
        return WARN(f"{ev} (missing {', '.join(missing)})")
    return FAIL(ev)


# R12 ------------------------------------------------------------------------
@check("min_words")
def min_words(page: PageData, params: dict, ctx: Context) -> Result:
    n = page.word_count
    ev = f"{n:,} words of visible text (incl. navigation and footer)"
    return PASS(ev) if n >= params.get("min_words", 400) else FAIL(ev)


# R13 ------------------------------------------------------------------------
@check("image_alt")
def image_alt(page: PageData, params: dict, ctx: Context) -> Result:
    total, missing = page.images_total, page.images_no_alt
    ev = f"{missing} of {total} images without alt"
    if total == 0:
        return PASS("No images")
    ratio = (total - missing) / total
    if ratio >= params.get("pass_ratio", 0.9):
        return PASS(ev)
    if ratio < params.get("fail_ratio", 0):
        return FAIL(ev)
    return WARN(ev)
