"""Offline checks of generated JSON-LD.

1. schema.org vocabulary (kit/schemaorg/schemaorg-current-https.jsonld, the official release file):
   every @type is a schema.org class, every property exists and is allowed on that type (domainIncludes,
   following subClassOf), every enumeration value (https://schema.org/InStock ...) is a member of the
   property's range, and nested objects have a type the property accepts.
2. Google's required properties for merchant listings / product variants / return and shipping
   policies (developers.google.com/search/docs/appearance/structured-data/..., read 3 Dec 2026).
3. A fixed list of things only Google's Rich Results Test (or Merchant Center) can confirm.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

VOCAB = Path(__file__).parent / "schemaorg" / "schemaorg-current-https.jsonld"
SCHEMA = "https://schema.org/"
DATATYPES = {"Text", "URL", "Number", "Integer", "Float", "Boolean", "Date", "DateTime", "Time", "CssSelectorType",
             "XPathType", "PronounceableText", "DataType"}


def _ids(v) -> list[str]:
    if v is None:
        return []
    v = v if isinstance(v, list) else [v]
    return [x["@id"].removeprefix("schema:") for x in v if isinstance(x, dict) and "@id" in x]


@dataclass
class Vocab:
    classes: dict[str, set[str]] = field(default_factory=dict)  # class -> direct superclasses
    props: dict[str, tuple[set[str], set[str]]] = field(default_factory=dict)  # prop -> (domains, ranges)
    members: dict[str, str] = field(default_factory=dict)  # enum member -> enum class

    def ancestors(self, cls: str) -> set[str]:
        out, todo = set(), [cls]
        while todo:
            c = todo.pop()
            if c in out:
                continue
            out.add(c)
            todo.extend(self.classes.get(c, ()))
        return out

    def is_a(self, cls: str, target: str) -> bool:
        return target in self.ancestors(cls)


@lru_cache(maxsize=1)
def vocab() -> Vocab:
    v = Vocab()
    for n in json.loads(VOCAB.read_text(encoding="utf-8"))["@graph"]:
        nid = n["@id"].removeprefix("schema:")
        types = n.get("@type")
        types = types if isinstance(types, list) else [types]
        if "rdfs:Class" in types:
            v.classes[nid] = set(_ids(n.get("rdfs:subClassOf")))
        elif "rdf:Property" in types:
            v.props[nid] = (set(_ids(n.get("schema:domainIncludes"))), set(_ids(n.get("schema:rangeIncludes"))))
        else:
            enum = next((t.removeprefix("schema:") for t in types if isinstance(t, str) and t.startswith("schema:")), None)
            if enum:
                v.members[nid] = enum
    return v


@dataclass
class Issue:
    level: str  # "error" | "warning"
    path: str
    message: str


def _types(node: dict) -> list[str]:
    t = node.get("@type", [])
    return [t] if isinstance(t, str) else list(t)


def check_vocabulary(doc: dict | list) -> list[Issue]:
    v = vocab()
    issues: list[Issue] = []

    def walk(node: Any, path: str, allowed_ranges: set[str] | None) -> None:
        if isinstance(node, list):
            for i, x in enumerate(node):
                walk(x, f"{path}[{i}]", allowed_ranges)
            return
        if isinstance(node, str) and node.startswith(SCHEMA) and allowed_ranges is not None:
            name = node.removeprefix(SCHEMA)
            if name in v.members:
                enum = v.members[name]
                if not any(v.is_a(enum, r) for r in allowed_ranges) and not allowed_ranges & {"Text", "URL"}:
                    issues.append(Issue("error", path, f"{name} is a {enum}, not one of {sorted(allowed_ranges)}"))
            elif name in v.props:  # e.g. variesBy: https://schema.org/color
                pass
            elif name not in v.classes and not allowed_ranges & {"URL", "Text"}:
                issues.append(Issue("error", path, f"{node} is not a schema.org term"))
            return
        if not isinstance(node, dict):
            return
        types = _types(node)
        if not types:
            if "@id" in node and len(node) == 1:
                return  # a reference
            if "@graph" in node:
                walk(node["@graph"], f"{path}.@graph", None)
                return
            issues.append(Issue("warning", path, "object has no @type"))
        for t in types:
            if t not in v.classes:
                issues.append(Issue("error", path, f"@type {t} is not a schema.org class"))
        if allowed_ranges and types and all(t in v.classes for t in types):
            if not any(v.is_a(t, r) for t in types for r in allowed_ranges):
                issues.append(Issue("error", path, f"{'/'.join(types)} is not allowed here (expects {sorted(allowed_ranges)})"))
        ancestors = set().union(*(v.ancestors(t) for t in types)) if types else set()
        for k, val in node.items():
            if k.startswith("@"):
                if k == "@graph":
                    walk(val, f"{path}.@graph", None)
                continue
            p = f"{path}.{k}"
            if k not in v.props:
                issues.append(Issue("error", p, f"{k} is not a schema.org property"))
                continue
            domains, ranges = v.props[k]
            if ancestors and domains and not (ancestors & domains):
                issues.append(Issue("error", p, f"{k} is not a property of {'/'.join(types)} (domain: {sorted(domains)})"))
            _check_literal(val, ranges, p, issues)
            walk(val, p, ranges)

    walk(doc, "$", None)
    return issues


def _check_literal(val, ranges: set[str], path: str, issues: list[Issue]) -> None:
    vals = val if isinstance(val, list) else [val]
    for x in vals:
        if isinstance(x, bool):
            if not ranges & {"Boolean", "Text"}:
                issues.append(Issue("error", path, f"boolean given, expects {sorted(ranges)}"))
        elif isinstance(x, (int, float)):
            if not ranges & {"Number", "Integer", "Float", "Text", "QuantitativeValue"}:
                issues.append(Issue("error", path, f"number given, expects {sorted(ranges)}"))
        elif isinstance(x, str) and not x.startswith(SCHEMA):
            # plain text where only objects are allowed: schema.org tolerates Text everywhere, Google not
            if not ranges & (DATATYPES | {"Thing"}) and not any(r.endswith("Enumeration") for r in ranges):
                issues.append(Issue("warning", path, f"text given, schema.org expects {sorted(ranges)}"))


# --- Google required properties --------------------------------------------------------------

def _nodes(doc) -> list[dict]:
    out: list[dict] = []

    def walk(n):
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            if "@type" in n:
                out.append(n)
            for k, v in n.items():
                if k != "@context":
                    walk(v)
    walk(doc)
    return out


def _resolve(doc, n):
    """Follow an {"@id": ...} reference to the full node in the same document."""
    if isinstance(n, dict) and set(n) == {"@id"}:
        for x in _nodes(doc):
            if x.get("@id") == n["@id"]:
                return x
    return n


def check_google(doc) -> list[Issue]:
    issues: list[Issue] = []

    def need(cond, path, msg, level="error"):
        if not cond:
            issues.append(Issue(level, path, msg))

    for n in _nodes(doc):
        t = _types(n)
        nid = n.get("@id") or n.get("sku") or n.get("name") or "?"
        path = f"{'/'.join(t)}[{nid}]"
        if "ProductGroup" in t:
            need(n.get("name"), path, "ProductGroup needs name (product-variants)")
            need(n.get("productGroupID"), path, "productGroupID recommended (product-variants)", "warning")
            need(n.get("variesBy"), path, "variesBy recommended (product-variants)", "warning")
            for i, var in enumerate(n.get("hasVariant") or []):
                vp = f"{path}.hasVariant[{i}]"
                need(var.get("sku") or var.get("gtin"), vp, "each variant needs a unique id: sku or gtin")
                need(var.get("inProductGroupWithID") in (None, n.get("productGroupID")), vp,
                     "inProductGroupWithID must equal the group's productGroupID")
        if "Product" in t:
            need(n.get("name"), path, "Product needs name (merchant listing)")
            need(n.get("image"), path, "Product needs image (merchant listing)")
            need(n.get("offers"), path, "Product needs offers (merchant listing)")
        if "Offer" in t:
            need(n.get("price") is not None or (n.get("priceSpecification") or {}).get("price") is not None, path,
                 "Offer needs price")
            need(n.get("priceCurrency") or (n.get("priceSpecification") or {}).get("priceCurrency"), path,
                 "Offer needs priceCurrency")
            need(n.get("availability"), path, "availability recommended", "warning")
        if "AggregateRating" in t:
            need(n.get("ratingValue") is not None, path, "AggregateRating needs ratingValue")
            need(n.get("ratingCount") is not None or n.get("reviewCount") is not None, path,
                 "AggregateRating needs ratingCount or reviewCount")
        if "MerchantReturnPolicy" in t:
            if not n.get("merchantReturnLink"):
                need(n.get("applicableCountry"), path, "MerchantReturnPolicy needs applicableCountry (or merchantReturnLink)")
                need(n.get("returnPolicyCategory"), path, "MerchantReturnPolicy needs returnPolicyCategory (or merchantReturnLink)")
            if str(n.get("returnPolicyCategory", "")).endswith("MerchantReturnFiniteReturnWindow"):
                need(n.get("merchantReturnDays") is not None, path, "merchantReturnDays is required for a finite return window")
            if str(n.get("returnFees", "")).endswith("ReturnShippingFees"):
                need(n.get("returnShippingFeesAmount"), path, "ReturnShippingFees needs returnShippingFeesAmount")
            elif n.get("returnShippingFeesAmount"):
                issues.append(Issue("error", path, "returnShippingFeesAmount only goes with returnFees ReturnShippingFees"))
        if "OfferShippingDetails" in t:
            rate = n.get("shippingRate") or {}
            need(rate.get("currency"), path, "shippingRate.currency is required")
            need(rate.get("value") is not None or rate.get("maxValue") is not None, path, "shippingRate.value is required")
            need(n.get("shippingDestination"), path, "shippingDestination is required")
            need(n.get("deliveryTime"), path, "deliveryTime is required (merchant listing)")
            dt = n.get("deliveryTime") or {}
            for part in ("handlingTime", "transitTime"):
                q = dt.get(part)
                if q:
                    need(all(k in q for k in ("minValue", "maxValue", "unitCode")), f"{path}.deliveryTime.{part}",
                         f"{part} needs minValue, maxValue and unitCode")
                else:
                    need(False, f"{path}.deliveryTime", f"{part} recommended", "warning")
    return issues


# Things a local check can't settle.
RICH_RESULTS_CONFIRM = [
    ("Product variants / merchant listing eligibility",
     "Paste each generated block (or the page once deployed) into https://search.google.com/test/rich-results; "
     "the local check only covers vocabulary and Google's documented required fields."),
    ("Variant URLs",
     "Each hasVariant url must open the page with that shade preselected (correct image, price, availability). "
     "The kit uses the per-shade URL the page itself publishes; only a live test shows Google resolves it."),
    ("GTINs outside the US",
     "UK and DE pages show no GTINs; the kit joined them from the US JSON-LD by identical SKU. Confirm in Merchant Center "
     "that the same SKU carries the same GTIN in every market."),
    ("AggregateRating from the reviews widget",
     "Ratings are read from the Yotpo widget as shown. Google accepts product ratings collected on the site; confirm "
     "the Rich Results Test shows the review snippet and that counts match what Yotpo serves to Googlebot."),
    ("Return and shipping policy precedence",
     "Merchant Center / Search Console settings override product-level markup, which overrides organisation-level markup. "
     "If returns or shipping are already set in Merchant Center, markup values must agree with them."),
    ("Shipping rate",
     "The product-level shippingRate is the store's standard rate for an order below the free-shipping threshold, "
     "i.e. one unit of this product on its own. Confirm this matches the Merchant Center shipping settings."),
]


def validate(doc) -> dict:
    vocab_issues = check_vocabulary(doc)
    google_issues = check_google(doc)
    return {
        "vocabulary": [i.__dict__ for i in vocab_issues],
        "google": [i.__dict__ for i in google_issues],
        "errors": sum(1 for i in vocab_issues + google_issues if i.level == "error"),
        "warnings": sum(1 for i in vocab_issues + google_issues if i.level == "warning"),
    }
