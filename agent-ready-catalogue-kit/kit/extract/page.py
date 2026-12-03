"""Product page facts, each with the place on the page it came from.

Works on rendered HTML (lxml), so the same code runs on live pages and on saved fixtures.
Selectors were taken from the live US, UK and DE pages on 3 Dec 2026.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

from lxml import html as lxml_html

from kit.extract import jsonld
from kit.models import QA, ProductPage, Rating, S, Shade, Source

WS = re.compile(r"\s+")
CURRENCY_BY_SYMBOL = {"$": "USD", "£": "GBP", "€": "EUR"}

# Finish / coverage / skin type wording, English and German.
FINISH_RE = re.compile(r"^(?P<v>.{3,40}?)[ -]finish\b|^(?P<de>.{3,40}?)\s+Finish\b", re.I)
FINISH_IN_TEXT_RE = re.compile(r"\b(?P<v>(?:natural|radiant|dewy|matte|satin|luminous|glowy?)(?:[ -](?:natural|radiant|dewy|matte|satin|luminous|glow))*)[ -]finish\b", re.I)
COVERAGE_RE = re.compile(
    r"\b(?P<v>(?:buildable,?\s+)?(?:sheer|light|medium|full|high)(?:[- ]to[- ](?:light|medium|full|high))?(?:,?\s+buildable)?)[- ]coverage\b"
    r"|(?P<de>(?:mehrfach auftragbare,\s*)?(?:leichte|mittlere|starke|volle)(?:\s+bis\s+(?:leichte|mittlere|starke|volle))?)\s+Abdeckung",
    re.I)
SKIN_TYPE_RE = re.compile(
    r"\bfor\s+(?P<v>(?:all|oily|dry|combination|normal|sensitive|mature)(?:(?:,\s*|\s+(?:and|or)\s+)(?:oily|dry|combination|normal|sensitive|mature))*)\s+skin\s+types?\b"
    r"|\b(?P<v2>(?:oily|dry|combination|sensitive|mature)(?:(?:,\s*|\s+(?:and|or)\s+)(?:oily|dry|combination|normal|sensitive|mature))*)\s+skin\s+types?\b"
    r"|für\s+(?P<de>alle|ölige|trockene|Misch|normale|empfindliche)\w*\s+Hauttyp(?:en)?",
    re.I)
SUBSCRIPTION_RE = re.compile(r"Auto-?Replenish\w*|Subscribe (?:&|and) Save|Prepaid Annual Plan|\bAbo(?:-Service| Service|s)?\b")
TRIAL_RE = re.compile(r"Try Before You Buy|Teste bevor du zahlst")
# Wording that would touch Google's agentic-checkout (UCP) product restrictions.
RESTRICTION_RES = {
    "Installments": re.compile(r"\b(?:Afterpay|Klarna|Sezzle|Affirm|4 interest-free (?:payments|installments)|Ratenzahlung)\b", re.I),
    "Pre-order": re.compile(r"\bpre-?order\b|\bVorbestell\w*", re.I),
    "Personalized goods": re.compile(r"\b(?:personali[sz]ed (?:engraving|message|name|bottle)|engrav\w+|monogram\w*)\b", re.I),
    "Gifting": re.compile(r"\b(?:e-?gift card|gift wrap\w*|Geschenkverpackung)\b", re.I),
    "Age restricted": re.compile(r"\b(?:18\+|must be 18|age verification|Altersnachweis)\b", re.I),
    "Final sale": re.compile(r"\bfinal sale\b", re.I),
}


def clean(s: str | None) -> str:
    return WS.sub(" ", s or "").strip()


def _num(s: str) -> Decimal | None:
    s = re.sub(r"[^\d.,]", "", s)
    if re.search(r"\d,\d{2}$", s):  # 49,00 (German)
        s = s.replace(".", "").replace(",", ".")
    s = s.replace(",", "")
    try:
        return Decimal(re.sub(r"[^\d.]", "", s))
    except InvalidOperation:
        return None


def _visible_text(doc) -> str:
    body = doc.find("body")
    if body is None:
        return ""
    body = lxml_html.fromstring(lxml_html.tostring(body))
    for bad in body.xpath(".//script|.//style|.//noscript|.//template"):
        bad.drop_tree()
    return clean(body.text_content())


def _snippet(text: str, m: re.Match, width: int = 90) -> str:
    return "…" + text[max(0, m.start() - width): m.end() + width].strip() + "…"


def is_error_page(doc) -> bool:
    title = clean(doc.findtext(".//title"))
    return title.lower() in {"error page", "404 not found", "page not found"}


def extract(html: str, *, product: str, label: str, market: str, url: str, url_source: str,
            status: int | None, final_url: str | None = None, error: str | None = None,
            fetched_at: str | None = None) -> ProductPage:
    page = ProductPage(product=product, label=label, market=market, url=url, url_source=url_source,
                       status=status, final_url=final_url, error=error, fetched_at=fetched_at)
    if error or not html:
        return page
    doc = lxml_html.fromstring(html)
    if is_error_page(doc) and (status is None or status < 400):
        page.error = "Store shows its error page (\"Error Page\") for this URL"
    if status is not None and status >= 400:
        page.error = page.error or f"HTTP {status}"
    page.html_lang = doc.get("lang")
    page.canonical = next(iter(doc.xpath("//link[@rel='canonical']/@href")), None)
    page.hreflang = {a.get("hreflang"): a.get("href") for a in doc.xpath("//link[@rel='alternate'][@hreflang]")}
    if page.error:
        return page

    page.existing = jsonld.parse(html, url)
    _identity(doc, page, url)
    _price(doc, page, url)
    _shades(doc, html, page, url)
    _attributes(doc, page, url)
    _rating(doc, page, url)
    _breadcrumb(doc, page, url)
    _faq(doc, page, url)
    text = _visible_text(doc)
    if m := SUBSCRIPTION_RE.search(text):
        page.subscription_on_page = S(m.group(0), url, "dom:visible text", _snippet(text, m))
    if m := TRIAL_RE.search(text):
        page.trial_on_page = S(m.group(0), url, "dom:visible text", _snippet(text, m))
    page.pdf_links = sorted({h for h in doc.xpath("//a/@href") if h.lower().split("?")[0].endswith(".pdf")})
    for name, rx in RESTRICTION_RES.items():
        if m := rx.search(text):
            page.restriction_hits[name] = S(m.group(0), url, "dom:visible text", _snippet(text, m))
    return page


def _identity(doc, page: ProductPage, url: str) -> None:
    for h in doc.xpath("//h1"):
        t = clean(h.text_content())
        if t and "encore box" not in t.lower():
            page.name = S(t, url, "dom:h1")
            break
    pg = page.existing.product_group or page.existing.product
    if pg and pg.get("name"):
        page.markup_name = S(jsonld.text(pg["name"]), url, f"jsonld:{_type(pg)}.name")
    helper = doc.xpath("//section[contains(@class,'encore-helper')][@data-sku]")
    if helper:
        page.item_group_id = S(helper[0].get("data-sku"), url, "dom:section.encore-helper@data-sku",
                               f"data-product-name=\"{helper[0].get('data-product-name')}\"")
    elif pg and pg.get("productGroupID"):
        page.item_group_id = S(str(pg["productGroupID"]), url, "jsonld:ProductGroup.productGroupID")
    desc = doc.xpath("//div[contains(@class,'prod-description')]")
    if desc:
        d = desc[0]
        ps = [clean(p.text_content()) for p in d.xpath(".//p")]
        t = " ".join(p for p in ps if p) if any(ps) else clean("".join(d.xpath("./text()")))
        if t:
            page.description = S(t, url, "dom:div.prod-description")
    meta = doc.xpath("//meta[@name='description']/@content")
    if meta and clean(meta[0]):
        page.meta_description = S(clean(meta[0]), url, "dom:meta[name=description]")
    brand_node = next((n for n in page.existing.nodes if "Brand" in str(n.get("@type"))), None)
    title = clean(doc.findtext(".//title"))
    if brand_node and brand_node.get("name"):
        page.brand = S(jsonld.text(brand_node["name"]), url, "jsonld:Brand.name")
    elif pg and isinstance(pg.get("brand"), dict) and pg["brand"].get("name"):
        page.brand = S(jsonld.text(pg["brand"]["name"]), url, f"jsonld:{_type(pg)}.brand.name")
    elif " | " in title:
        page.brand = S(title.rsplit(" | ", 1)[1].strip(), url, "dom:title (text after the last \" | \")", title)
    og = doc.xpath("//meta[@property='og:image']/@content")
    if og:
        page.image = S(og[0], url, "dom:meta[property=og:image]")


def _type(n: dict) -> str:
    t = n.get("@type")
    return t if isinstance(t, str) else "/".join(t or [])


def _price(doc, page: ProductPage, url: str) -> None:
    for el in doc.xpath("//div[contains(@class,'price-box')]//span[contains(@class,'price')]"):
        t = clean(el.text_content())
        sym = next((c for c in CURRENCY_BY_SYMBOL if c in t), None)
        n = _num(t)
        if sym and n is not None:
            page.price = S(n, url, "dom:.price-box .price", t)
            page.currency = S(CURRENCY_BY_SYMBOL[sym], url, "dom:.price-box .price (currency symbol)", t)
            return


def _shades(doc, html: str, page: ProductPage, url: str) -> None:
    info = {e.get("data-id"): e for e in doc.xpath("//div[contains(@class,'amconf-image-container')][@data-sku]")}
    used = {}
    if m := re.search(r"usedProductsData\s*=\s*(\{.*?\})\s*;", html, re.S):
        try:
            used = json.loads(m.group(1))
        except ValueError:
            used = {}
    seen = set()
    for sw in doc.xpath("//div[contains(@class,'amconf-color-container')][@data-shade]"):
        opt = sw.get("data-shade")
        if opt in seen:
            continue
        seen.add(opt)
        name = clean(sw.get("title"))
        if not name:
            continue
        shade = Shade(name=S(name, url, f"dom:div.amconf-color-container[data-shade={opt}]@title"), option_id=opt)
        fam = (sw.get("data-family") or "").split("|")
        if len(fam) >= 3 and fam[2].strip():
            shade.undertone = S(fam[2].strip(), url, f"dom:div.amconf-color-container[data-shade={opt}]@data-family",
                                sw.get("data-family"))
        if len(fam) >= 2 and fam[1]:
            shade.tone_group = S(re.split(r"[-#]", fam[1])[0], url,
                                 f"dom:div.amconf-color-container[data-shade={opt}]@data-family", sw.get("data-family"))
        if hm := re.search(r"background:\s*(#[0-9A-Fa-f]{6})", sw.get("style") or ""):
            shade.hex = hm.group(1)
        im = info.get(opt)
        if im is not None:
            sel = f"dom:div.amconf-image-container[data-id={opt}]"
            shade.sku = S(im.get("data-sku"), url, f"{sel}@data-sku")
            if im.get("data-qty") in ("0", "1"):
                shade.in_stock = S(im.get("data-qty") == "1", url, f"{sel}@data-qty", f"data-qty=\"{im.get('data-qty')}\"")
            if im.get("data-tryathome") in ("0", "1"):
                shade.try_at_home = S(im.get("data-tryathome") == "1", url, f"{sel}@data-tryathome",
                                      f"data-tryathome=\"{im.get('data-tryathome')}\"")
        u = used.get(sw.get("data-id") or "")
        if isinstance(u, dict) and u.get("url") and (shade.sku is None or u.get("id") == shade.sku.value):
            shade.url = S(u["url"], url, f"script:usedProductsData[{sw.get('data-id')}].url")
        v = page.existing.variants.get(shade.sku.value) if shade.sku else None
        if v:
            base = f"jsonld:ProductGroup.hasVariant[sku={shade.sku.value}]"
            if v.get("gtin"):
                shade.gtin = S(str(v["gtin"]), url, f"{base}.gtin")
            if v.get("color"):
                shade.markup_color = S(str(v["color"]), url, f"{base}.color")
            if v.get("image"):
                img = v["image"] if isinstance(v["image"], str) else (v["image"].get("url") if isinstance(v["image"], dict) else None)
                if img:
                    shade.image = S(img, url, f"{base}.image")
            off = v.get("offers") if isinstance(v.get("offers"), dict) else {}
            if off.get("availability"):
                shade.markup_availability = S(str(off["availability"]).rsplit("/", 1)[-1], url, f"{base}.offers.availability")
            if off.get("price") is not None:
                shade.markup_price = S(Decimal(str(off["price"])), url, f"{base}.offers.price")
        page.shades.append(shade)
    stock = [s for s in page.shades if s.in_stock is not None]
    if stock:
        n_in = sum(1 for s in stock if s.in_stock.value)
        page.availability = S("InStock" if n_in else "OutOfStock", url, "dom:div.amconf-image-container@data-qty",
                              f"{n_in} of {len(stock)} shades in stock")


def _attributes(doc, page: ProductPage, url: str) -> None:
    lists = doc.xpath("//div[contains(@class,'tab_left')]/ul")
    feature_ul = next((ul for ul in lists if re.search(r"finish|coverage|Abdeckung", ul.text_content(), re.I)), None)
    if feature_ul is not None:
        page.features = [clean(li.text_content()) for li in feature_ul.xpath("./li") if clean(li.text_content())]
    places: list[tuple[str, str]] = [(f, "dom:div.tab_left ul li (product details)") for f in page.features]
    if page.description:
        places.append((page.description.value, "dom:div.prod-description"))
    for p in doc.xpath("//div[contains(@class,'tab_left')]/p"):
        places.append((clean(p.text_content()), "dom:div.tab_left p (product details)"))
    mentions: dict[str, list] = {"finish": [], "coverage": [], "skin_type": []}
    for text, method in places:
        for m in FINISH_IN_TEXT_RE.finditer(text):
            mentions["finish"].append(S(m.group("v"), url, method, text[:160]))
        if not FINISH_IN_TEXT_RE.search(text) and (m := FINISH_RE.search(text)) and len(text) < 80:
            v = m.group("v") or m.group("de")
            mentions["finish"].append(S(v.strip(" ,"), url, method, text))
        for m in COVERAGE_RE.finditer(text):
            mentions["coverage"].append(S((m.group("v") or m.group("de")).strip(), url, method, text[:160]))
        for m in SKIN_TYPE_RE.finditer(text):
            v = m.group("v") or m.group("v2") or m.group("de")
            mentions["skin_type"].append(S(v.strip(), url, method, text[:160]))
    pg = page.existing.product_group or page.existing.product or {}
    for prop in pg.get("additionalProperty") or []:
        if not isinstance(prop, dict):
            continue
        n, v = str(prop.get("name", "")).lower(), prop.get("value")
        if n in ("finish", "coverage") and isinstance(v, str):
            mentions[n].append(S(v, url, f"jsonld:{_type(pg)}.additionalProperty[name={prop.get('name')}]"))
        if n == "form" and isinstance(v, str):
            page.form = S(v, url, f"jsonld:{_type(pg)}.additionalProperty[name=Form]")
    page.mentions = {k: v for k, v in mentions.items() if v}
    # The visible statement wins over markup; the first visible one is the product-details bullet.
    page.finish = next(iter(mentions["finish"]), None)
    page.coverage = next(iter(mentions["coverage"]), None)
    seen = set()
    for s in mentions["skin_type"]:
        if s.value.lower() not in seen:
            seen.add(s.value.lower())
            page.skin_types.append(s)
    if pg.get("size"):
        page.size = S(str(pg["size"]), url, f"jsonld:{_type(pg)}.size")
    else:
        for f in page.features:
            if m := re.search(r"\b(\d+\s*ML\s*/\s*\d+(?:\.\d+)?\s*FL\.?\s*OZ)\b", f, re.I):
                page.size = S(m.group(1), url, "dom:div.tab_left ul li (product details)", f)
                break


RATING_ARIA = re.compile(r"([\d.]+) out of (\d+) star rating\.\s*([\d,.]+) Reviews", re.I)
RATING_WIDGET = re.compile(r"(\d(?:\.\d)?) (?:out of|von) (\d) (?:stars|Sternen)\s*([\d.,]+)\s*(?:total reviews|Bewertungen|Reviews)", re.I)
COUNT_ONLY = re.compile(r"^([\d.,]+)\s*(?:Reviews|Bewertungen)$", re.I)


def _rating(doc, page: ProductPage, url: str) -> None:
    for lab in doc.xpath("//a[contains(@class,'yotpo-sr-bottom-line-summary')]/@aria-label"):
        if m := RATING_ARIA.search(lab):
            page.rating = Rating(value=Decimal(m.group(1)), best=Decimal(m.group(2)), count=int(re.sub(r"\D", "", m.group(3))),
                                 source=Source(url=url, method="dom:a.yotpo-sr-bottom-line-summary@aria-label", evidence=lab))
            return
    for w in doc.xpath("//div[contains(@class,'yotpo-widget-instance')]"):
        t = clean(w.text_content())
        if m := RATING_WIDGET.search(t):
            page.rating = Rating(value=Decimal(m.group(1)), best=Decimal(m.group(2)), count=int(re.sub(r"\D", "", m.group(3))),
                                 source=Source(url=url, method="dom:div.yotpo-widget-instance (reviews widget)",
                                               evidence=t[m.start():m.end()]))
            return
    for w in doc.xpath("//div[contains(@class,'yotpo-widget-instance')]"):
        if m := COUNT_ONLY.match(clean(w.text_content())):
            page.rating = Rating(count=int(re.sub(r"\D", "", m.group(1))),
                                 source=Source(url=url, method="dom:div.yotpo-widget-instance (star summary)",
                                               evidence=clean(w.text_content())))
            return


def _breadcrumb(doc, page: ProductPage, url: str) -> None:
    for li in doc.xpath("//div[contains(@class,'breadcrumbs')]//li"):
        t = clean(li.text_content()).strip("| ").strip()
        if t:
            page.breadcrumb.append(S(t, url, "dom:.breadcrumbs li"))
            a = li.xpath(".//a/@href")
            page.breadcrumb_links.append(a[0] if a else None)


def _faq(doc, page: ProductPage, url: str) -> None:
    for i, d in enumerate(doc.xpath("//details[contains(@class,'faq__item')]")):
        q = clean("".join(x.text_content() for x in d.xpath("./summary")))
        a = clean("".join(x.text_content() for x in d.xpath("./div[contains(@class,'faq__answer')]")))
        if q and a:
            page.faq.append(QA(question=q, answer=a, source=Source(url=url, method=f"dom:details.faq__item[{i}]")))
