"""Sitewide rules R14–R17. Each returns one result per run, stored under page_id "_site"."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from gate.checks import check
from gate.checks.util import fmt_int, norm_text, store_root, valid_hreflang
from gate.models import FAIL, NA, PASS, WARN, Context, Result


def _now(ctx: Context) -> datetime:
    return ctx.settings.get("_now") or datetime.now(timezone.utc)


# R14 ------------------------------------------------------------------------
@check("review_counts_consistent", site=True)
def review_counts_consistent(params: dict, ctx: Context) -> Result:
    groups: dict[str, list] = defaultdict(list)
    for p in ctx.pages:
        if p.spec.type == "pdp" and p.spec.group and p.reviews_visible is not None:
            groups[p.spec.group].append(p)
    multi = {g: ps for g, ps in groups.items() if len({p.spec.market for p in ps}) > 1}
    claims = [p for p in ctx.pages if p.spec.type == "home" and p.review_claim]
    claim_note = f" Homepage claims “{claims[0].review_claim}”." if claims else ""
    if not multi:
        return NA("No product is checked in more than one market with a visible review count." + claim_note)
    lines, bad = [], False
    for g, ps in sorted(multi.items()):
        counts = {p.reviews_visible for p in ps}
        name = ps[0].spec.label.rsplit(" ", 1)[0] if ps[0].spec.label else g
        lines.append(f"{name}: " + " · ".join(f"{p.spec.market} {fmt_int(p.reviews_visible)}" for p in ps))
        bad |= len(counts) > 1
    ev = "Review counts shown on " + "; ".join(lines) + "." + claim_note
    return WARN(ev) if bad else PASS(ev)


# R15 ------------------------------------------------------------------------
def _indexable(p) -> bool:
    d = ",".join(x for x in (p.robots, p.x_robots_tag) if x).lower()
    return p.ok and "noindex" not in d


@check("quiz_explainer", site=True)
def quiz_explainer(params: dict, ctx: Context) -> Result:
    quizzes = [p for p in ctx.pages if p.spec.type == "quiz"]
    if not quizzes:
        return NA("No quiz page in urls.yaml")
    q = quizzes[0]
    q_state = f"Quiz robots = {q.robots or '(none)'}"
    q_state += " (allowed)" if not _indexable(q) else ""
    keywords = [norm_text(k) for k in params.get("keywords", [])]
    candidates = []
    for p in ctx.pages:
        if p.spec.type == "quiz" or not _indexable(p) or not p.quiz_links:
            continue
        hay = norm_text(" ".join([p.title or "", p.spec.url, " ".join(h.text for h in p.h1s if h.visible)]))
        if any(k and k in hay for k in keywords):
            candidates.append(p)
    if candidates:
        p = candidates[0]
        return PASS(f"{q_state}; {p.spec.label} ({p.spec.url}) is indexable and links to it.")
    linkers = [p.spec.label for p in ctx.pages if p.spec.type != "quiz" and p.quiz_links and _indexable(p)]
    extra = f" Pages that only link to it: {', '.join(linkers[:5])}." if linkers else ""
    return FAIL(f"{q_state}, but none of the {len(ctx.pages)} pages is an indexable explainer "
                f"that links to it.{extra}")


# R16 ------------------------------------------------------------------------
def _parse_date(s: str) -> datetime | None:
    s = s.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.replace("Z", "+00:00"), fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@check("sitemap_current", site=True)
def sitemap_current(params: dict, ctx: Context) -> Result:
    site = ctx.site
    if site is None or site.robots_txt_status is None:
        return NA("Sitewide data was not collected")
    max_age = params.get("max_age_days", 30)
    problems, facts = [], []
    if site.robots_sitemaps:
        facts.append("robots.txt lists " + ", ".join(_path(u) for u in site.robots_sitemaps))
    else:
        problems.append("robots.txt lists no sitemap")
    children = [s for s in site.sitemaps if s.kind == "urlset"]
    indexes = [s for s in site.sitemaps if s.kind == "sitemapindex"]
    broken = [s for s in site.sitemaps if s.status_code != 200 or s.error]
    for s in broken:
        problems.append(f"{_path(s.url)} returns {s.status_code or s.error}")
    dates = [d for s in site.sitemaps for d in (_parse_date(x) for x in s.lastmods) if d]
    if indexes and children:
        facts.append(f"{len(children)} child sitemap{'s' if len(children) != 1 else ''}")
    if dates:
        newest = max(dates)
        age = (_now(ctx) - newest).days
        if age > max_age:
            problems.append(f"newest lastmod {newest.date().isoformat()} ({age} days old, limit {max_age})")
        else:
            facts.append(f"newest lastmod {newest.date().isoformat()}")
    elif site.sitemaps:
        problems.append("no lastmod dates in the sitemaps")
    if site.sitemap_xml_status != 200:
        problems.append(f"/sitemap.xml returns {site.sitemap_xml_status or 'no response'}")
    ev = "; ".join(facts + problems) + "."
    return FAIL(ev) if problems else PASS(ev)


def _path(u: str) -> str:
    from urllib.parse import urlsplit
    s = urlsplit(u)
    return s.path or "/"


# R17 ------------------------------------------------------------------------
@check("hreflang_consistent", site=True)
def hreflang_consistent(params: dict, ctx: Context) -> Result:
    # code -> store root -> pages using it
    usage: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    invalid: set[str] = set()
    pages_with = [p for p in ctx.pages if p.hreflang]
    if not pages_with:
        return NA("No page has hreflang tags")
    for p in pages_with:
        for code, href in p.hreflang:
            usage[code.lower()][store_root(href)].append(p.spec.label)
            if not valid_hreflang(code):
                invalid.add(code)
    problems = []
    for code, roots in sorted(usage.items()):
        if len(roots) < 2:
            continue
        # Report the minority target against the majority.
        ordered = sorted(roots.items(), key=lambda kv: -len(kv[1]))
        major_root, _ = ordered[0]
        for root, labels in ordered[1:]:
            who = labels[0] if len(labels) == 1 else f"{len(labels)} pages"
            problems.append(f"{who}: {code} → {root} while other pages use {major_root}")
    for code in sorted(invalid):
        problems.append(f"“{code}” is not a valid language code")
    if not problems:
        return PASS(f"{len(usage)} hreflang codes point to the same storefront on all {len(pages_with)} pages.")
    return FAIL("; ".join(problems[:4]) + (f"; and {len(problems) - 4} more" if len(problems) > 4 else "") + ".")
