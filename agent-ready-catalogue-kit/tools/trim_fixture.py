# Usage: python tools/trim_fixture.py snapshots/<key>.html tests/fixtures/<key>.html
"""Trim a rendered page into a small test fixture: drop scripts (except JSON-LD and usedProductsData),
styles, svg, iframes, noscript, and most of the reviews widget body."""
import re, sys
from lxml import html, etree
src, dst = sys.argv[1], sys.argv[2]
doc = html.fromstring(open(src, encoding="utf-8").read())
for el in doc.xpath("//script"):
    t = el.text or ""
    if el.get("type") == "application/ld+json":
        continue
    if "usedProductsData" in t:
        m = re.search(r"usedProductsData\s*=\s*\{.*?\}\s*;", t, re.S)
        el.text = "var " + m.group(0) if m else ""
        for k in list(el.attrib): del el.attrib[k]
        continue
    el.drop_tree()
for el in doc.xpath("//style|//svg|//iframe|//noscript|//link[@rel='stylesheet']|//link[@rel='preload']|//img|//picture|//video|//source|//template"):
    el.drop_tree()
# the reviews widget lists hundreds of reviews; keep only the headline text
for w in doc.xpath("//div[contains(@class,'yotpo-widget-instance')]"):
    txt = re.sub(r"\s+", " ", w.text_content()).strip()
    m = re.search(r"\d(?:\.\d)? (?:out of|von) \d (?:stars|Sternen)\s*[\d.,]+\s*(?:total reviews|Bewertungen|Reviews)", txt)
    keep = m.group(0) if m else txt[:80]
    for c in list(w): w.remove(c)
    w.text = keep
# drop hidden mega menus and footers
for el in doc.xpath("//footer|//nav|//header"):
    if not el.xpath(".//*[contains(@class,'breadcrumbs')]"):
        el.drop_tree()
for el in doc.xpath("//*[@style]"):
    if not "amconf" in (el.get("class") or ""):
        del el.attrib["style"]
out = html.tostring(doc, encoding="unicode", doctype="<!DOCTYPE html>")
out = re.sub(r"\n\s*\n+", "\n", out)
open(dst, "w", encoding="utf-8").write(out)
print(dst, len(out))
