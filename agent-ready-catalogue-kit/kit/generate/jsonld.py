"""Proposed JSON-LD per product page: ProductGroup + variants + Offer + return/shipping policy + breadcrumb.

Every value comes from a Sourced fact (recorded in the sidecar with its page and method). A fact that
isn't on any page is left out of the JSON-LD and listed as TODO in the sidecar, never filled in.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from kit.models import Policy, ProductPage, Shade, Source, Sourced, Todo

SCHEMA = "https://schema.org/"


class Trace:
    """Collects where each emitted value came from, and what had to be left out."""

    def __init__(self, where: str):
        self.where = where
        self.sources: dict[str, dict] = {}
        self.todos: list[Todo] = []
        self._per_variant: dict[tuple[str, str], list[str]] = {}

    def variant_todo(self, field: str, sku: str, reason: str) -> None:
        self._per_variant.setdefault((field, reason), []).append(sku)

    def finish(self, n_variants: int) -> None:
        for (field, reason), skus in self._per_variant.items():
            ex = ", ".join(skus[:3]) + (" …" if len(skus) > 3 else "")
            self.todos.append(Todo(where=self.where, field=f"hasVariant[*].{field}",
                                   reason=f"{reason}: {len(skus)} of {n_variants} shades ({ex})"))
        self._per_variant.clear()

    def put(self, obj: dict, key: str, fact: Sourced | None, path: str, *, value: Any = None,
            todo: str | None = None, note: str | None = None) -> bool:
        if fact is None:
            if todo:
                self.todos.append(Todo(where=self.where, field=path, reason=todo))
            return False
        obj[key] = fact.value if value is None else value
        self.sources[path] = {**fact.source.model_dump(exclude_none=True), **({"note": note} if note else {})}
        return True

    def src(self, fact: Sourced, path: str, note: str | None = None) -> None:
        self.sources[path] = {**fact.source.model_dump(exclude_none=True), **({"note": note} if note else {})}

    def derived(self, path: str, source: Source, note: str) -> None:
        self.sources[path] = {**source.model_dump(exclude_none=True), "note": note}


def _num(d: Decimal) -> int | float:
    return int(d) if d == d.to_integral_value() else float(d)


def _gtin_index(pages: list[ProductPage]) -> dict[str, Sourced]:
    """SKU -> GTIN from any page that shows it (only the US pages do today)."""
    out: dict[str, Sourced] = {}
    for p in pages:
        for s in p.shades:
            if s.sku and s.gtin and s.sku.value not in out:
                out[s.sku.value] = s.gtin
    return out


def build(page: ProductPage, policy: Policy | None, country: str, all_pages: list[ProductPage],
          faq_url: str) -> tuple[dict | None, Trace]:
    tr = Trace(f"jsonld/{page.key}.json")
    if not page.ok:
        tr.todos.append(Todo(where=tr.where, field="(page)", reason=f"No live page to describe: {page.error or page.status}"))
        return None, tr
    base = (page.canonical or page.url).rstrip("/")
    org_id = "https://www.ilmakiage.com/#org"
    graph: list[dict] = []

    # --- return policy and shipping (one per market, referenced from each Offer) ---------------
    ret_id = ship_id = None
    if policy is not None:
        ret = _return_policy(policy, country, faq_url, tr)
        if ret:
            ret_id = ret["@id"]
            graph.append(ret)
        ship = _shipping(policy, page, country, tr)
        if ship:
            ship_id = ship["@id"]
            graph.append(ship)
    else:
        tr.todos.append(Todo(where=tr.where, field="MerchantReturnPolicy / OfferShippingDetails",
                             reason="FAQ page for this market could not be read"))

    # --- ProductGroup ---------------------------------------------------------------------------
    pg: dict[str, Any] = {"@type": "ProductGroup", "@id": f"{base}#product"}
    tr.put(pg, "name", page.markup_name or page.name, "ProductGroup.name", todo="no product name on the page")
    tr.put(pg, "description", page.description or page.meta_description, "ProductGroup.description",
           todo="no product description on the page")
    pg["url"] = base
    tr.derived("ProductGroup.url", Source(url=page.url, method="dom:link[rel=canonical]" if page.canonical else "page URL"),
               "canonical URL of the page")
    tr.put(pg, "image", page.image, "ProductGroup.image", todo="no product image URL on the page")
    if page.brand:
        pg["brand"] = {"@type": "Brand", "name": page.brand.value}
        tr.src(page.brand, "ProductGroup.brand.name")
    else:
        tr.todos.append(Todo(where=tr.where, field="ProductGroup.brand", reason="brand name not shown"))
    tr.put(pg, "productGroupID", page.item_group_id, "ProductGroup.productGroupID",
           todo="no parent SKU on the page; Merchant Center item_group_id needed")
    if page.shades:
        pg["variesBy"] = [f"{SCHEMA}color"]
        tr.derived("ProductGroup.variesBy", page.shades[0].name.source,
                   "the page's shade picker is the only variant choice; shades map to schema.org/color")
    props = []
    for label, fact in (("Finish", page.finish), ("Coverage", page.coverage)):
        if fact:
            props.append({"@type": "PropertyValue", "name": label, "value": fact.value})
            tr.src(fact, f"ProductGroup.additionalProperty[{label}]")
        else:
            tr.todos.append(Todo(where=tr.where, field=f"additionalProperty {label}", reason=f"{label.lower()} not stated on the page"))
    for s in page.skin_types:
        props.append({"@type": "PropertyValue", "name": "Skin type", "value": s.value})
        tr.src(s, "ProductGroup.additionalProperty[Skin type]")
    if not page.skin_types:
        tr.todos.append(Todo(where=tr.where, field="additionalProperty Skin type",
                             reason="the page names no skin types (it says \"all skin tones\", which is about shade range)"))
    if props:
        pg["additionalProperty"] = props
    if page.rating and page.rating.value is not None and page.rating.count:
        pg["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": _num(page.rating.value),
                                 "reviewCount": page.rating.count, "bestRating": _num(page.rating.best or Decimal(5))}
        tr.sources["ProductGroup.aggregateRating"] = page.rating.source.model_dump(exclude_none=True)
    else:
        tr.todos.append(Todo(where=tr.where, field="ProductGroup.aggregateRating",
                             reason="no star rating and review count shown on the page" if not page.rating
                             else "review count shown but no star rating"))

    gtins = _gtin_index(all_pages)
    variants = []
    for shade in page.shades:
        v = _variant(page, shade, pg, gtins, ret_id, ship_id, tr)
        if v:
            variants.append(v)
    tr.finish(len(page.shades))
    if variants:
        pg["hasVariant"] = variants
    else:
        tr.todos.append(Todo(where=tr.where, field="ProductGroup.hasVariant", reason="no shades found on the page"))
    graph.insert(0, pg)

    # --- breadcrumb ----------------------------------------------------------------------------
    if page.breadcrumb:
        items = []
        for i, (b, link) in enumerate(zip(page.breadcrumb, page.breadcrumb_links), start=1):
            it = {"@type": "ListItem", "position": i, "name": b.value}
            href = link or (base if i == len(page.breadcrumb) else None)
            if href:
                it["item"] = href
            items.append(it)
            tr.src(b, f"BreadcrumbList.itemListElement[{i}]")
        graph.append({"@type": "BreadcrumbList", "@id": f"{base}#breadcrumb", "itemListElement": items})
    else:
        tr.todos.append(Todo(where=tr.where, field="BreadcrumbList", reason="no breadcrumb shown"))
    return {"@context": "https://schema.org", "@graph": graph}, tr


def _variant(page: ProductPage, shade: Shade, pg: dict, gtins: dict, ret_id, ship_id, tr: Trace) -> dict | None:
    sku = shade.sku.value if shade.sku else None
    key = f"hasVariant[{sku or shade.name.value}]"
    v: dict[str, Any] = {"@type": "Product"}
    if not tr.put(v, "sku", shade.sku, f"{key}.sku", todo="no SKU for this shade on the page"):
        return None
    if pg.get("name"):
        v["name"] = f"{pg['name']} - Shade {shade.name.value}"
        tr.derived(f"{key}.name", shade.name.source, "product name + \" - Shade \" + the shade label shown in the picker")
    gtin = shade.gtin
    note = None
    if gtin is None and sku in gtins:
        gtin, note = gtins[sku], "joined by identical SKU from the page that shows it (US JSON-LD); confirm per market"
    if not tr.put(v, "gtin", gtin, f"{key}.gtin", note=note):
        tr.variant_todo("gtin", sku, "no GTIN on any page for this SKU")
    color = shade.markup_color or shade.name
    tr.put(v, "color", color, f"{key}.color")
    tr.put(v, "image", shade.image, f"{key}.image")
    if not shade.image and page.image:
        v["image"] = page.image.value
        tr.derived(f"{key}.image", page.image.source, "no per-shade image on this page; product image used")
    if pg.get("productGroupID"):
        v["inProductGroupWithID"] = pg["productGroupID"]
    if shade.undertone:
        v["additionalProperty"] = [{"@type": "PropertyValue", "name": "Undertone", "value": shade.undertone.value}]
        tr.src(shade.undertone, f"{key}.additionalProperty[Undertone]")
    url = shade.url
    if url:
        v["url"] = url.value
        tr.src(url, f"{key}.url")
    else:
        tr.variant_todo("url", sku, "the page publishes no per-shade URL; Google needs one URL per variant")
    offer: dict[str, Any] = {"@type": "Offer"}
    price = page.price  # the visible price; existing markup is only compared, never copied
    tr.put(offer, "price", price, f"{key}.offers.price", value=_num(price.value) if price else None,
           todo="no price on the page")
    tr.put(offer, "priceCurrency", page.currency, f"{key}.offers.priceCurrency", todo="no currency on the page")
    if shade.in_stock is not None:
        offer["availability"] = f"{SCHEMA}{'InStock' if shade.in_stock.value else 'OutOfStock'}"
        tr.src(shade.in_stock, f"{key}.offers.availability")
    else:
        tr.variant_todo("offers.availability", sku, "stock not shown for this shade")
    if url:
        offer["url"] = url.value
    if ret_id:
        offer["hasMerchantReturnPolicy"] = {"@id": ret_id}
    if ship_id:
        offer["shippingDetails"] = {"@id": ship_id}
    v["offers"] = offer
    return v


def _return_policy(pol: Policy, country: str, faq_url: str, tr: Trace) -> dict | None:
    if pol.return_days is None:
        tr.todos.append(Todo(where=tr.where, field="MerchantReturnPolicy", reason="return window not found on the FAQ page"))
        return None
    r: dict[str, Any] = {"@type": "MerchantReturnPolicy", "@id": f"{faq_url}#return-policy",
                         "applicableCountry": country,
                         "returnPolicyCategory": f"{SCHEMA}MerchantReturnFiniteReturnWindow",
                         "merchantReturnDays": pol.return_days.value,
                         "merchantReturnLink": faq_url}
    tr.derived("MerchantReturnPolicy.applicableCountry", Source(url=faq_url, method="store market"),
               "country of the store this FAQ belongs to")
    tr.src(pol.return_days, "MerchantReturnPolicy.merchantReturnDays")
    tr.src(pol.return_days, "MerchantReturnPolicy.returnPolicyCategory", note="a fixed number of days = finite window")
    if pol.free_returns and pol.free_returns.value:
        r["returnFees"] = f"{SCHEMA}FreeReturn"
        tr.src(pol.free_returns, "MerchantReturnPolicy.returnFees", note="prepaid return label")
    else:
        tr.todos.append(Todo(where=tr.where, field="MerchantReturnPolicy.returnFees", reason="return cost not stated"))
    methods = []
    if pol.return_by_mail and pol.return_by_mail.value:
        methods.append(f"{SCHEMA}ReturnByMail")
        tr.src(pol.return_by_mail, "MerchantReturnPolicy.returnMethod")
    if methods:
        r["returnMethod"] = methods if len(methods) > 1 else methods[0]
    if pol.return_label:
        r["returnLabelSource"] = f"{SCHEMA}ReturnLabelDownloadAndPrint"
        tr.src(pol.return_label, "MerchantReturnPolicy.returnLabelSource")
    return r


def _shipping(pol: Policy, page: ProductPage, country: str, tr: Trace) -> dict | None:
    missing = [n for n, f in (("standard shipping rate", pol.ship_rate), ("free-shipping threshold", pol.ship_free_over),
                              ("price", page.price), ("currency", page.currency)) if f is None]
    if missing:
        tr.todos.append(Todo(where=tr.where, field="OfferShippingDetails", reason="not on the FAQ page: " + ", ".join(missing)))
        return None
    rate = Decimal(0) if page.price.value >= pol.ship_free_over.value else pol.ship_rate.value
    s: dict[str, Any] = {
        "@type": "OfferShippingDetails", "@id": f"{pol.url}#shipping-{country.lower()}",
        "shippingRate": {"@type": "MonetaryAmount", "value": _num(rate), "currency": page.currency.value},
        "shippingDestination": {"@type": "DefinedRegion", "addressCountry": country},
    }
    tr.src(pol.ship_rate if rate else pol.ship_free_over, "OfferShippingDetails.shippingRate",
           note=f"one unit at {page.price.value} {page.currency.value} is "
                f"{'at or over' if not rate else 'under'} the {pol.ship_free_over.value} free-shipping threshold")
    tr.derived("OfferShippingDetails.shippingDestination", Source(url=pol.url, method="store market"),
               "country of the store this FAQ belongs to")
    if not pol.ship_transit or pol.ship_notes:
        reason = pol.ship_notes[0] if pol.ship_notes else "delivery time not stated on the FAQ page"
        tr.todos.append(Todo(where=tr.where, field="OfferShippingDetails",
                             reason=f"left out: Google requires deliveryTime, and {reason[0].lower() + reason[1:]}"))
        for k in [k for k in tr.sources if k.startswith("OfferShippingDetails")]:
            del tr.sources[k]
        return None
    lo, hi = pol.ship_transit.value
    s["deliveryTime"] = {"@type": "ShippingDeliveryTime",
                         "transitTime": {"@type": "QuantitativeValue", "minValue": lo, "maxValue": hi, "unitCode": "DAY"}}
    tr.src(pol.ship_transit, "OfferShippingDetails.deliveryTime.transitTime")
    tr.todos.append(Todo(where=tr.where, field="OfferShippingDetails.deliveryTime.handlingTime",
                         reason="handling time (days before dispatch) is not stated on the FAQ page"))
    return s
