"""Gap report: for each product × market and each field in config/requirements.yaml,
present / missing / inconsistent now (before), and in the generated output (after)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
import yaml

from kit.generate.feed import Row
from kit.models import Gap, PageGaps, ProductPage

REQUIREMENTS = Path(__file__).resolve().parent.parent / "config" / "requirements.yaml"


@dataclass
class Ctx:
    page: ProductPage
    siblings: list[ProductPage]  # same product, other markets (live or not)
    doc: dict | None  # generated JSON-LD
    rows: list[Row]  # generated feed rows for this page


def load_requirements(path: Path = REQUIREMENTS) -> tuple[list[dict], dict[str, str]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data["fields"], data["docs"]


# --- helpers --------------------------------------------------------------------------------------

def _types(n) -> list[str]:
    t = n.get("@type", []) if isinstance(n, dict) else []
    return [t] if isinstance(t, str) else list(t)


def _all_nodes(x) -> list[dict]:
    out = []
    if isinstance(x, list):
        for i in x:
            out += _all_nodes(i)
    elif isinstance(x, dict):
        if "@type" in x:
            out.append(x)
        for v in x.values():
            out += _all_nodes(v)
    return out


def _group(nodes: list[dict]) -> dict | None:
    return next((n for n in nodes if "ProductGroup" in _types(n)), None) or \
        next((n for n in nodes if "Product" in _types(n) and n.get("hasVariant") is None and n.get("offers")), None)


def _variants(nodes: list[dict]) -> list[dict]:
    g = _group(nodes)
    if g is None:
        return []
    if "ProductGroup" in _types(g):
        return [v for v in g.get("hasVariant") or [] if isinstance(v, dict)]
    return [g]


def _offers(v: dict) -> list[dict]:
    o = v.get("offers")
    return [x for x in (o if isinstance(o, list) else [o]) if isinstance(x, dict)]


def _count(n: int, total: int, what: str) -> str:
    return f"{n} of {total} {what}"


Result = tuple[str, str]  # (status, evidence)


# --- schema.org checks: run on existing nodes (before) or generated nodes (after) ------------------

def sd_productgroup(nodes, c: Ctx) -> Result:
    g = _group(nodes)
    if g and "ProductGroup" in _types(g):
        return "present", f"ProductGroup with productGroupID {g.get('productGroupID', '—')}"
    if g:
        return "missing", "only a single Product, no ProductGroup"
    return "missing", "no Product or ProductGroup markup (types on page: " + (", ".join(sorted({t for n in nodes for t in _types(n)})) or "none") + ")"


def _group_prop(prop: str, label: str | None = None):
    def check(nodes, c: Ctx) -> Result:
        g = _group(nodes)
        if not g:
            return "missing", "no product markup"
        v = g.get(prop)
        if v:
            s = v.get("name") if isinstance(v, dict) else (v if isinstance(v, str) else str(v)[:80])
            return "present", f"{label or prop}: {str(s)[:100]}"
        return "missing", f"{label or prop} not in the product markup"
    return check


sd_name = _group_prop("name")
sd_image = _group_prop("image")
sd_brand = _group_prop("brand", "brand")
sd_description = _group_prop("description")


def sd_variesby(nodes, c: Ctx) -> Result:
    g = _group(nodes)
    if g and g.get("variesBy"):
        return "present", f"variesBy {g['variesBy']}"
    return "missing", "no variesBy"


def sd_variants(nodes, c: Ctx) -> Result:
    vs = _variants(nodes)
    n_page = len(c.page.shades)
    if not vs or (len(vs) == 1 and "ProductGroup" not in _types(_group(nodes) or {})):
        return "missing", f"page shows {n_page} shades, markup has no variants"
    if len(vs) != n_page:
        return "inconsistent", f"markup has {len(vs)} variants, the shade picker shows {n_page}"
    return "present", f"{len(vs)} variants = {n_page} shades in the picker"


def _variant_prop(prop: str, label: str):
    def check(nodes, c: Ctx) -> Result:
        vs = _variants(nodes)
        if not vs:
            return "missing", "no variants in markup"
        n = sum(1 for v in vs if v.get(prop))
        if n == len(vs):
            return "present", _count(n, len(vs), f"variants have {label}")
        return ("missing" if n == 0 else "inconsistent"), _count(n, len(vs), f"variants have {label}")
    return check


sd_color = _variant_prop("color", "color")
sd_gtin = _variant_prop("gtin", "gtin")


def sd_variant_id(nodes, c: Ctx) -> Result:
    vs = _variants(nodes)
    if not vs:
        return "missing", "no variants in markup"
    n = sum(1 for v in vs if v.get("sku") or v.get("gtin"))
    return ("present" if n == len(vs) else "missing"), _count(n, len(vs), "variants have sku or gtin")


def sd_variant_url(nodes, c: Ctx) -> Result:
    vs = _variants(nodes)
    if not vs:
        return "missing", "no variants in markup"
    with_url = [v for v in vs if v.get("url")]
    if not with_url:
        return "missing", "variants have no url"
    page_urls = {s.sku.value: s.url.value for s in c.page.shades if s.sku and s.url}
    differ = [v for v in with_url if v.get("sku") in page_urls and page_urls[v["sku"]] != v["url"]]
    if differ:
        v = differ[0]
        return "inconsistent", (f"{len(differ)} variant URLs differ from the shade URL the page publishes, e.g. "
                                f"{v['url']} vs {page_urls[v['sku']]}")
    if len(with_url) < len(vs):
        return "inconsistent", _count(len(with_url), len(vs), "variants have url")
    return "present", _count(len(with_url), len(vs), "variants have url")


def sd_offer(nodes, c: Ctx) -> Result:
    vs = _variants(nodes)
    n = sum(1 for v in vs if _offers(v))
    if not vs or n == 0:
        return "missing", "no Offer in the markup"
    return ("present" if n == len(vs) else "inconsistent"), _count(n, len(vs), "variants have an Offer")


def sd_price(nodes, c: Ctx) -> Result:
    offers = [o for v in _variants(nodes) for o in _offers(v)]
    if not offers:
        return "missing", "no Offer price"
    p = c.page
    bad = [o for o in offers if p.price and (o.get("price") is None or float(o["price"]) != float(p.price.value)
                                             or (p.currency and o.get("priceCurrency") != p.currency.value))]
    if bad:
        o = bad[0]
        return "inconsistent", (f"markup {o.get('price')} {o.get('priceCurrency')} vs page "
                                f"{p.price.source.evidence if p.price else '—'} ({len(bad)} offers)")
    return "present", f"{offers[0].get('price')} {offers[0].get('priceCurrency')} matches the page price"


def sd_availability(nodes, c: Ctx) -> Result:
    vs = _variants(nodes)
    if not vs or not any(o.get("availability") for v in vs for o in _offers(v)):
        return "missing", "no availability in the markup"
    stock = {s.sku.value: s.in_stock.value for s in c.page.shades if s.sku and s.in_stock is not None}
    bad = []
    for v in vs:
        for o in _offers(v):
            a = str(o.get("availability", "")).rsplit("/", 1)[-1]
            if v.get("sku") in stock and a and (a == "InStock") != stock[v["sku"]]:
                bad.append(f"{v['sku']}: markup {a}, page {'in stock' if stock[v['sku']] else 'out of stock'}")
    if bad:
        return "inconsistent", f"markup and page differ for {len(bad)} of {len(stock)} shades: " + "; ".join(bad[:3])
    return "present", f"markup availability matches the page for all {len(stock)} shades"


def sd_rating(nodes, c: Ctx) -> Result:
    g = _group(nodes)
    ar = (g or {}).get("aggregateRating")
    shown = c.page.rating
    if not ar:
        return "missing", ("page shows " + f"{shown.value} / {shown.count:,} reviews" if shown and shown.count else
                           "no rating in markup") + ", markup has no AggregateRating"
    cnt = ar.get("reviewCount") or ar.get("ratingCount")
    if shown and shown.count and cnt and int(cnt) != shown.count:
        return "inconsistent", f"markup {cnt} reviews, page shows {shown.count:,}"
    return "present", f"ratingValue {ar.get('ratingValue')}, {cnt} reviews"


def sd_return(nodes, c: Ctx) -> Result:
    pol = next((n for n in nodes if "MerchantReturnPolicy" in _types(n)), None)
    if pol:
        return "present", f"{pol.get('merchantReturnDays', '?')} days, {str(pol.get('returnFees', '')).rsplit('/', 1)[-1]}"
    return "missing", "no MerchantReturnPolicy (product or organisation level)"


def sd_shipping(nodes, c: Ctx) -> Result:
    if any("OfferShippingDetails" in _types(n) for n in nodes):
        return "present", "OfferShippingDetails on the Offers"
    org = next((n for n in nodes if "ShippingService" in _types(n)), None)
    if org:
        return "missing", f"no OfferShippingDetails; organisation-level ShippingService \"{org.get('name', '')}\" only"
    return "missing", "no shipping markup"


def sd_breadcrumb(nodes, c: Ctx) -> Result:
    bc = next((n for n in nodes if "BreadcrumbList" in _types(n)), None)
    if not bc:
        return "missing", "no BreadcrumbList; page shows " + " › ".join(b.value for b in c.page.breadcrumb)
    names = [str(i.get("name", "")) for i in bc.get("itemListElement") or [] if isinstance(i, dict)]
    shown = [b.value for b in c.page.breadcrumb]
    if shown and names != shown:
        return "inconsistent", f"markup {' › '.join(names)} vs page {' › '.join(shown)}"
    return "present", " › ".join(names)


# --- Merchant Center / conversational: is the value on the page (before) / in the feed (after) ----

def mc_id(p: ProductPage) -> Result:
    n = sum(1 for s in p.shades if s.sku)
    return ("present" if n and n == len(p.shades) else "missing"), _count(n, len(p.shades), "shades show a SKU")


def mc_item_group_id(p: ProductPage) -> Result:
    return ("present", f"{p.item_group_id.value} ({p.item_group_id.source.method})") if p.item_group_id else ("missing", "no parent SKU")


def mc_title(p: ProductPage) -> Result:
    return ("present", p.name.value) if p.name else ("missing", "no H1")


def mc_description(p: ProductPage) -> Result:
    return ("present", p.description.value[:90] + "…") if p.description else ("missing", "no description block")


def mc_link(p: ProductPage) -> Result:
    n = sum(1 for s in p.shades if s.url)
    if n == 0:
        return "missing", "the page publishes no per-shade URL"
    return ("present" if n == len(p.shades) else "inconsistent"), _count(n, len(p.shades), "shades have their own URL")


def mc_price(p: ProductPage) -> Result:
    return ("present", p.price.source.evidence or str(p.price.value)) if p.price else ("missing", "no price shown")


def mc_availability(p: ProductPage) -> Result:
    return ("present", p.availability.source.evidence or "") if p.availability else ("missing", "stock not shown")


def mc_gtin(p: ProductPage) -> Result:
    n = sum(1 for s in p.shades if s.gtin)
    if n == 0:
        return "missing", "no GTIN on this page"
    return ("present" if n == len(p.shades) else "inconsistent"), _count(n, len(p.shades), "shades have a GTIN in markup")


def mc_color(p: ProductPage) -> Result:
    labels = [s.name.value for s in p.shades]
    if labels and all(re.fullmatch(r"\d+[A-Z]?", x) for x in labels):
        return "missing", f"shades are labelled by number ({', '.join(labels[:4])} …); Google doesn't accept numbers as color"
    return ("present", ", ".join(labels[:4])) if labels else ("missing", "no shades")


def _detail(label: str, get):
    def check(p: ProductPage) -> Result:
        v = get(p)
        if v:
            return "present", v
        return "missing", f"{label} not stated on the page"
    return check


mc_detail_finish = _detail("finish", lambda p: f"\"{p.finish.value}\" ({p.finish.source.method})" if p.finish else None)
mc_detail_coverage = _detail("coverage", lambda p: f"\"{p.coverage.value}\" ({p.coverage.source.method})" if p.coverage else None)
mc_detail_skin = _detail("skin type", lambda p: ", ".join(f"\"{s.value}\"" for s in p.skin_types) or None)
mc_detail_undertone = _detail("undertone", lambda p: (_count(sum(1 for s in p.shades if s.undertone), len(p.shades),
                                                             "shades show an undertone (swatch data-family)")
                                                      if any(s.undertone for s in p.shades) else None))


def cv_qa(p: ProductPage) -> Result:
    return ("present", f"{len(p.faq)} Q&As on the page") if p.faq else ("missing", "no FAQ on the product page")


def cv_variant_option(p: ProductPage) -> Result:
    return ("present", f"{len(p.shades)} shades in the picker") if p.shades else ("missing", "no shade picker")


def cv_related(p: ProductPage) -> Result:
    return "missing", "no related-product relationship with an id or GTIN on the page"


def cv_document(p: ProductPage) -> Result:
    return ("present", ", ".join(p.pdf_links[:3])) if p.pdf_links else ("missing", "no PDF linked from the page")


def cv_group_title(p: ProductPage) -> Result:
    t = p.markup_name or p.name
    return ("present", t.value) if t else ("missing", "no name")


FEED_COLUMN = {"mc_id": "id", "mc_item_group_id": "item_group_id", "mc_link": "link", "mc_price": "price",
               "mc_availability": "availability", "mc_gtin": "gtin", "mc_color": "color",
               "mc_detail_finish": ("product_detail", ":Finish:"), "mc_detail_coverage": ("product_detail", ":Coverage:"),
               "mc_detail_skin": ("product_detail", ":Skin type:"), "mc_detail_undertone": ("product_detail", ":Undertone:"), "cv_qa": "question_and_answer", "cv_variant_option": "variant_option",
               "cv_related": "related_product", "cv_document": "document_link", "cv_group_title": "item_group_title"}


def _feed_after(col, rows: list[Row]) -> Result:
    if not rows:
        return "missing", "no feed rows"
    col, needle = col if isinstance(col, tuple) else (col, "")
    n = sum(1 for r in rows if r.values.get(col) and needle in r.values[col])
    if needle and n == 0:
        return "missing", f"not in product_detail: not stated on the page"
    if n == len(rows):
        return "present", _count(n, len(rows), "rows filled")
    todo = next((r.todo[col] for r in rows if col in r.todo), "")
    return ("missing" if n == 0 else "inconsistent"), f"{_count(n, len(rows), 'rows filled')}" + (f"; TODO: {todo}" if todo else "")


# --- consistency ---------------------------------------------------------------------------------

def _norm(s: str) -> frozenset[str]:
    s = re.sub(r"[-,/]", " ", s.lower())
    drop = {"buildable", "to", "bis", "mehrfach", "auftragbare", "finish", "coverage", "abdeckung"}
    return frozenset(w for w in s.split() if w not in drop)


def x_copy(p: ProductPage) -> Result:
    problems = []
    cov = {}
    for s in p.mentions.get("coverage", []):
        cov.setdefault(_norm(s.value), s)
    if len(cov) > 1:
        problems.append("coverage stated as " + " / ".join(f"\"{s.value}\" ({s.source.method.split(':', 1)[0]})" for s in cov.values()))
    fin = {}
    for s in p.mentions.get("finish", []):
        fin.setdefault(_norm(s.value), s)
    keys = list(fin)
    clash = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:] if not (a <= b or b <= a)]
    if clash:
        a, b = clash[0]
        problems.append(f"finish stated as \"{fin[a].value}\" and \"{fin[b].value}\"")
    if problems:
        return "inconsistent", "; ".join(problems)
    if not p.mentions:
        return "missing", "no finish or coverage statement found"
    return "present", "finish and coverage agree wherever they're stated"


def x_reviews(p: ProductPage, siblings: list[ProductPage]) -> Result:
    others = [s for s in siblings if s.ok and s.rating and s.rating.count and s.market != p.market]
    if not p.rating or not p.rating.count:
        return "missing", "no review count shown"
    if not others:
        return "n/a", "no other live market page for this product"
    vals = {p.market: (p.rating.value, p.rating.count)} | {s.market: (s.rating.value, s.rating.count) for s in others}
    text = "; ".join(f"{m}: {v[0] if v[0] is not None else '—'} ★, {v[1]:,} reviews" for m, v in vals.items())
    if len({v[1] for v in vals.values()}) > 1 or len({v[0] for v in vals.values()}) > 1:
        return "inconsistent", text
    return "present", text


# --- main ----------------------------------------------------------------------------------------

SD_CHECKS = {k: v for k, v in globals().items() if k.startswith("sd_") and callable(v)}
PAGE_CHECKS = {k: v for k, v in globals().items() if (k.startswith("mc_") or k.startswith("cv_")) and callable(v)}


def page_gaps(c: Ctx, fields: list[dict], docs: dict[str, str]) -> PageGaps:
    p = c.page
    out = PageGaps(product=p.product, market=p.market, url=p.url, page_status=p.status)
    for f in fields:
        fid, doc = f["id"], docs.get(f.get("doc", ""), f.get("doc"))
        g = Gap(group=f["group"], field=f["field"], level=f["level"], status="missing", evidence="", doc=doc)
        if not p.ok:
            g.evidence = f"page not live: {p.error or p.status}"
            g.after, g.after_note = "missing", "nothing generated for a page that doesn't exist"
        elif fid in SD_CHECKS:
            g.status, g.evidence = SD_CHECKS[fid](_all_nodes(p.existing.nodes), c)
            if c.doc:
                g.after, g.after_note = SD_CHECKS[fid](_all_nodes(c.doc), c)
        elif fid in PAGE_CHECKS:
            g.status, g.evidence = PAGE_CHECKS[fid](p)
            col = FEED_COLUMN.get(fid)
            if col:
                g.after, g.after_note = _feed_after(col, c.rows)
            else:
                g.after, g.after_note = g.status, "primary-feed field, not in the supplemental feed; value on the page shown"
        elif fid == "x_copy":
            g.status, g.evidence = x_copy(p)
            g.after, g.after_note = g.status, "content fix on the page; the kit uses the product-details bullet"
        elif fid == "x_reviews":
            g.status, g.evidence = x_reviews(p, c.siblings)
            g.after, g.after_note = g.status, "the kit copies each market's own figures; the difference stays visible"
        if f.get("note") and g.status != "present":
            g.evidence = f"{g.evidence} · {f['note']}"
        out.gaps.append(g)
    return out


def headline(all_gaps: list[PageGaps], live_only: bool = True) -> dict:
    cells = [pg for pg in all_gaps if not live_only or (pg.page_status and pg.page_status < 400 and not
                                                         all(g.evidence.startswith("page not live") for g in pg.gaps))]
    req = [g for pg in cells for g in pg.gaps if g.level == "required"]
    return {"cells": len(cells), "required": len(req),
            "present_before": sum(1 for g in req if g.status == "present"),
            "present_after": sum(1 for g in req if g.after == "present"),
            "inconsistent_before": sum(1 for pg in cells for g in pg.gaps if g.status == "inconsistent")}
