"""Merchant Center supplemental feed rows (one row per shade per market).

Files written by the CLI:
  feed/supplemental-<market>.tsv   upload files, one per market data source; unknown cells are left empty
                                   (an empty cell in a supplemental source changes nothing)
  feed/supplemental.tsv            all markets in one file for review, with a `market` column and
                                   TODO(...) in every cell the pages could not fill
  feed/supplemental.sources.tsv    id, market, attribute, page URL, method: where each value came from

Attribute syntax and limits: support.google.com/merchants/answer/17085370 (conversational attributes)
and /7052112 (product data specification), read 3 Dec 2026.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from kit.models import ProductPage, Sourced

QA_MAX_LEN, QA_MAX_PAIRS, QA_MAX_TOTAL = 1000, 30, 10000
DETAIL_MAX_ATTR, DETAIL_MAX_VALUE = 140, 1000
ITEM_GROUP_TITLE_MAX = 150
ID_MAX = 50

UPLOAD_COLUMNS = ["id", "item_group_id", "item_group_title", "link", "price", "availability", "gtin", "color",
                  "variant_option", "product_detail", "question_and_answer", "related_product", "document_link"]
REVIEW_COLUMNS = ["market"] + UPLOAD_COLUMNS
AVAIL = {True: "in_stock", False: "out_of_stock"}


@dataclass
class Row:
    market: str
    product: str
    values: dict[str, str] = field(default_factory=dict)
    todo: dict[str, str] = field(default_factory=dict)
    sources: dict[str, tuple[str, str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def set(self, attr: str, value: str, fact: Sourced | None = None, *, url: str | None = None, method: str | None = None):
        self.values[attr] = value
        if fact is not None:
            self.sources[attr] = (fact.source.url, fact.source.method)
        elif url and method:
            self.sources[attr] = (url, method)


def esc_option(s: str) -> str:
    """variant_option values: comma, colon and backslash are reserved."""
    return re.sub(r"([\\,:])", r"\\\1", s)


def esc_quoted(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def qa_value(pairs: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Build question_and_answer within Google's limits. Pairs that don't fit are skipped, never cut."""
    out, skipped, total = [], [], 0
    for q, a in pairs:
        if len(q) > QA_MAX_LEN or len(a) > QA_MAX_LEN:
            skipped.append(f"\"{q[:60]}\" (over {QA_MAX_LEN} characters)")
            continue
        if len(out) >= QA_MAX_PAIRS:
            skipped.append(f"\"{q[:60]}\" (more than {QA_MAX_PAIRS} pairs)")
            continue
        piece = f"\"{esc_quoted(q)}\":\"{esc_quoted(a)}\""
        if total + len(q) + len(a) > QA_MAX_TOTAL:
            skipped.append(f"\"{q[:60]}\" (over {QA_MAX_TOTAL} characters in total)")
            continue
        total += len(q) + len(a)
        out.append(piece)
    return ", ".join(out), skipped


def detail(section: str, attr: str, value: str) -> str:
    return f"{section}:{attr}:\"{esc_quoted(value[:DETAIL_MAX_VALUE])}\""


def rows_for(page: ProductPage, gtin_index: dict[str, Sourced]) -> list[Row]:
    if not page.ok:
        return []
    rows = []
    group_title = page.markup_name or page.name
    qa, skipped = qa_value([(x.question, x.answer) for x in page.faq])
    details_group = []
    for label, fact in (("Finish", page.finish), ("Coverage", page.coverage)):
        if fact:
            details_group.append((label, fact))
    for s in page.skin_types:
        details_group.append(("Skin type", s))
    for shade in page.shades:
        if not shade.sku:
            continue
        r = Row(market=page.market, product=page.product)
        sku = shade.sku.value
        if len(sku) > ID_MAX:
            r.notes.append(f"SKU {sku} is longer than {ID_MAX} characters")
        r.set("id", sku, shade.sku)
        r.notes.append("id = the SKU shown on the page; it must match the id in the primary feed")
        if page.item_group_id:
            r.set("item_group_id", page.item_group_id.value, page.item_group_id)
        else:
            r.todo["item_group_id"] = "no parent SKU on the page"
        if group_title:
            r.set("item_group_title", group_title.value[:ITEM_GROUP_TITLE_MAX], group_title)
        if shade.url:
            r.set("link", shade.url.value, shade.url)
        else:
            r.todo["link"] = "no per-shade URL on the page (primary feed link stays)"
        if page.price and page.currency:
            r.set("price", f"{page.price.value:.2f} {page.currency.value}", page.price)
        else:
            r.todo["price"] = "no price on the page"
        if shade.in_stock is not None:
            r.set("availability", AVAIL[shade.in_stock.value], shade.in_stock)
        else:
            r.todo["availability"] = "stock not shown for this shade"
        gtin = shade.gtin or gtin_index.get(sku)
        if gtin:
            r.set("gtin", gtin.value, gtin)
            if shade.gtin is None:
                r.sources["gtin"] = (gtin.source.url, gtin.source.method + " (joined by SKU)")
        else:
            r.todo["gtin"] = "no GTIN on any page for this SKU"
        r.todo["color"] = (f"shade label is \"{shade.name.value}\"; Google doesn't accept numbers as color. "
                           "Needs a shade name from the merchant, or leave color empty and rely on variant_option")
        r.set("variant_option", f"Shade:{esc_option(shade.name.value)}", shade.name)
        d = [detail("Product details", label, f.value) for label, f in details_group]
        if shade.undertone:
            d.append(detail("Product details", "Undertone", shade.undertone.value))
        if shade.tone_group:
            d.append(detail("Product details", "Shade depth", shade.tone_group.value))
        if d:
            r.set("product_detail", ",".join(d), url=page.url,
                  method="; ".join([f"{label}: {f.source.method}" for label, f in details_group]
                                   + (["Undertone/Shade depth: " + shade.undertone.source.method] if shade.undertone else [])))
        if not page.skin_types:
            r.notes.append("product_detail has no skin type: the page names none")
        if qa:
            r.set("question_and_answer", qa, url=page.url, method="dom:details.faq__item (FAQ on the product page)")
            if skipped:
                r.notes.append("Q&A skipped: " + "; ".join(skipped))
        else:
            r.todo["question_and_answer"] = "the product page has no FAQ"
        r.todo["related_product"] = "no related-product facts on the page with an id or GTIN; merchant decision"
        r.todo["document_link"] = "no PDF (ingredient list, SDS) linked from the page"
        rows.append(r)
    return rows


def tsv_line(cells: list[str]) -> str:
    return "\t".join(c.replace("\t", " ").replace("\r", " ").replace("\n", " ") for c in cells)


def upload_tsv(rows: list[Row]) -> str:
    lines = [tsv_line(UPLOAD_COLUMNS)]
    lines += [tsv_line([r.values.get(c, "") for c in UPLOAD_COLUMNS]) for r in rows]
    return "\n".join(lines) + "\n"


def review_tsv(rows: list[Row]) -> str:
    lines = [tsv_line(REVIEW_COLUMNS)]
    for r in rows:
        cells = [r.market]
        for c in UPLOAD_COLUMNS:
            cells.append(r.values[c] if c in r.values else (f"TODO({r.todo[c]})" if c in r.todo else ""))
        lines.append(tsv_line(cells))
    return "\n".join(lines) + "\n"


def sources_tsv(rows: list[Row]) -> str:
    lines = [tsv_line(["id", "market", "attribute", "page_url", "method"])]
    for r in rows:
        for attr, (url, method) in r.sources.items():
            lines.append(tsv_line([r.values.get("id", ""), r.market, attr, url, method]))
    return "\n".join(lines) + "\n"
