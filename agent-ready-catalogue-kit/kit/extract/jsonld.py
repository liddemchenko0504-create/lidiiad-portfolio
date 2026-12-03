"""Existing JSON-LD on a page: which types and fields it already gives Google and agents."""
from __future__ import annotations

import json
import re
from typing import Any

import extruct

from kit.models import QA, ExistingMarkup, Source

_TAG = re.compile(r"<[^>]+>")


def _types(node: dict) -> list[str]:
    t = node.get("@type", [])
    return [t] if isinstance(t, str) else list(t)


def nodes(html: str) -> list[dict[str, Any]]:
    """Every top-level JSON-LD node, with @graph flattened."""
    try:
        data = extruct.extract(html, syntaxes=["json-ld"], uniform=True, errors="ignore")["json-ld"]
    except Exception:
        data = []
    out: list[dict] = []
    for block in data:
        if not isinstance(block, dict):
            continue
        graph = block.get("@graph")
        if isinstance(graph, list):
            out.extend(n for n in graph if isinstance(n, dict))
        else:
            out.append(block)
    return out


def _paths(node: Any, prefix: str, acc: set[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k.startswith("@"):
                continue
            p = f"{prefix}.{k}"
            acc.add(p)
            _paths(v, p, acc)
    elif isinstance(node, list):
        for v in node:
            _paths(v, prefix, acc)


def text(v: Any) -> str:
    """Plain text of a JSON-LD string value (answers can hold HTML)."""
    if isinstance(v, dict):
        v = v.get("text") or v.get("name") or ""
    return re.sub(r"\s+", " ", _TAG.sub("", str(v or ""))).strip()


def parse(html: str, url: str) -> ExistingMarkup:
    ns = nodes(html)
    m = ExistingMarkup(nodes=ns)
    fields: set[str] = set()
    for n in ns:
        types = _types(n)
        m.types.extend(t for t in types if t not in m.types)
        for t in types:
            _paths(n, t, fields)
        if "ProductGroup" in types and m.product_group is None:
            m.product_group = n
            for v in n.get("hasVariant") or []:
                if isinstance(v, dict) and v.get("sku"):
                    m.variants[str(v["sku"])] = v
        elif "Product" in types and m.product is None:
            m.product = n
        elif "BreadcrumbList" in types and not m.breadcrumb:
            items = sorted(n.get("itemListElement") or [], key=lambda i: i.get("position", 0) if isinstance(i, dict) else 0)
            for i in items:
                if isinstance(i, dict):
                    item = i.get("item")
                    m.breadcrumb.append(text(i.get("name") or (item.get("name") if isinstance(item, dict) else "")))
        elif "FAQPage" in types:
            for i, q in enumerate(n.get("mainEntity") or []):
                if not isinstance(q, dict):
                    continue
                m.faq.append(QA(question=text(q.get("name")), answer=text(q.get("acceptedAnswer")),
                                source=Source(url=url, method=f"jsonld:FAQPage.mainEntity[{i}]")))
    main = m.product_group or m.product
    if main and isinstance(main.get("aggregateRating"), dict):
        m.aggregate_rating = main["aggregateRating"]
    m.fields = sorted(fields)
    return m


def has(m: ExistingMarkup, path: str) -> bool:
    """True if the markup has the property path, e.g. 'ProductGroup.hasVariant.offers.price'."""
    return path in m.fields


def pretty(nodes_: list[dict]) -> str:
    if not nodes_:
        return "// no JSON-LD on this page"
    doc = {"@context": "https://schema.org", "@graph": nodes_} if len(nodes_) > 1 else nodes_[0]
    return json.dumps(doc, indent=2, ensure_ascii=False)
