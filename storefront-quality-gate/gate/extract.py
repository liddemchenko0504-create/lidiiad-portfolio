"""Turn a loaded Playwright page into PageData.

Visibility-dependent facts (H1 visibility, visible breadcrumb, visible review count, word count)
are read in the browser. JSON-LD is parsed with extruct from the rendered HTML.
Nothing here clicks, types or submits: it only reads the DOM.
"""
from __future__ import annotations

import re
from typing import Any

import extruct

from gate.config import PageSpec
from gate.models import H1, PageData

# Runs inside the page. Read-only: no clicks, no form access, no navigation.
EXTRACT_JS = r"""
(quizPatterns) => {
  const visible = (el) => {
    if (!el || !el.isConnected) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
      if (e.hasAttribute('hidden') || e.getAttribute('aria-hidden') === 'true') return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const txt = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const meta = (sel) => { const m = document.querySelector(sel); return m ? (m.getAttribute('content') ?? '') : null; };

  const h1s = [...document.querySelectorAll('h1')].map(h => { const v = visible(h); return { text: ((v ? h.innerText : h.textContent) || '').replace(/\s+/g, ' ').trim(), visible: v }; });
  const canonicalEl = document.querySelector('link[rel~="canonical" i]');
  const hreflang = [...document.querySelectorAll('link[rel~="alternate" i][hreflang]')]
      .map(l => [l.getAttribute('hreflang'), l.href]);

  // Visible breadcrumb: first visible element that looks like a breadcrumb.
  const bcSel = ['nav[aria-label*="readcrumb" i]', '[itemtype*="BreadcrumbList"]', '.breadcrumbs', '.breadcrumb',
                 '[class*="breadcrumb" i]', '[data-testid*="breadcrumb" i]'];
  let crumbs = [];
  for (const s of bcSel) {
    const el = [...document.querySelectorAll(s)].find(visible);
    if (!el) continue;
    let items = [...el.querySelectorAll('li')].filter(visible).map(txt).filter(Boolean);
    if (items.length < 2) items = [...el.querySelectorAll('a, span, strong')].filter(e => visible(e) && !e.querySelector('a, span, strong')).map(txt).filter(Boolean);
    if (items.length < 2) items = txt(el).split(/\s*[›>»\/|]\s*/).filter(Boolean);
    crumbs = items.map(t => t.replace(/^[›>»\/|\s]+|[›>»\/|\s]+$/g, '')).filter(Boolean);
    crumbs = crumbs.filter((t, i) => crumbs.indexOf(t) === i);
    if (crumbs.length) break;
  }

  // Visible review count: Yotpo widgets first, then any visible "N reviews" text near the top.
  const parseCount = (s) => {
    const m = s.match(/(\d{1,3}(?:[.,\s  ]\d{3})+|\d+)\s*(?:reviews?|bewertungen|rezensionen|ratings?)\b/i);
    return m ? parseInt(m[1].replace(/[^\d]/g, ''), 10) : null;
  };
  let reviews = null;
  const revSel = ['.yotpo-sum-reviews', '.yotpo-bottomline', '[class*="reviews-count" i]', '[class*="review-count" i]',
                  '[class*="bottomline" i]', '[class*="rating" i]', '[class*="review" i]'];
  outer: for (const s of revSel) {
    for (const el of document.querySelectorAll(s)) {
      if (!visible(el)) continue;
      const n = parseCount(txt(el));
      if (n !== null) { reviews = n; break outer; }
    }
  }
  const bodyText = document.body ? (document.body.innerText || '') : '';
  if (reviews === null) reviews = parseCount(bodyText.slice(0, 20000));
  const claim = bodyText.match(/\b(?:over|more than|über|mehr als)\s+[\d.,]+\s*(?:million|mio\.?|k)?\s+[^.\n]{0,25}?(?:reviews|bewertungen)/i);

  const words = bodyText.split(/\s+/).filter(w => /[\p{L}\p{N}]/u.test(w)).length;
  const imgs = [...document.querySelectorAll('img')];
  const noAlt = imgs.filter(i => !(i.getAttribute('alt') || '').trim()).length;
  const pats = quizPatterns.map(p => p.toLowerCase());
  const quiz = [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href)
      .filter(h => pats.some(p => h.toLowerCase().includes(p))))];

  return {
    title: document.title || null,
    meta_description: meta('meta[name="description" i]'),
    robots: meta('meta[name="robots" i]'),
    canonical: canonicalEl ? canonicalEl.href : null,
    h1s, hreflang,
    og_site_name: meta('meta[property="og:site_name" i]'),
    html_lang: document.documentElement.getAttribute('lang'),
    breadcrumb_visible: crumbs,
    reviews_visible: reviews,
    review_claim: claim ? claim[0].replace(/\s+/g, ' ').trim() : null,
    word_count: words,
    images_total: imgs.length,
    images_no_alt: noAlt,
    quiz_links: quiz.slice(0, 20),
  };
}
"""


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _type_label(node: dict) -> str | None:
    t = _as_list(node.get("@type"))
    t = [str(x).rsplit("/", 1)[-1] for x in t if x]
    return "/".join(t) if t else None


def parse_jsonld(html: str, base_url: str) -> dict[str, Any]:
    """Top-level and @graph types, the first AggregateRating, and the BreadcrumbList names."""
    try:
        data = extruct.extract(html, base_url=base_url, syntaxes=["json-ld"], uniform=False, errors="ignore")
        blocks = data.get("json-ld", [])
    except Exception:  # malformed JSON-LD must not crash the run
        blocks = []
    nodes: list[dict] = []
    for b in blocks:
        for item in _as_list(b):
            if not isinstance(item, dict):
                continue
            if "@graph" in item:
                nodes.extend(n for n in _as_list(item["@graph"]) if isinstance(n, dict))
            if item.get("@type"):
                nodes.append(item)

    types: list[str] = []
    for n in nodes:
        label = _type_label(n)
        if label and label not in types:
            types.append(label)

    rating = None
    crumbs: list[str] = []

    def walk(obj: Any):
        nonlocal rating, crumbs
        if isinstance(obj, dict):
            t = set(_as_list(obj.get("@type")))
            if rating is None and "AggregateRating" in t:
                rating = {k: obj.get(k) for k in ("ratingValue", "reviewCount", "ratingCount", "bestRating")}
            if not crumbs and "BreadcrumbList" in t:
                items = sorted(_as_list(obj.get("itemListElement")),
                               key=lambda e: int(e.get("position", 0)) if isinstance(e, dict) and str(e.get("position", "0")).isdigit() else 0)
                for e in items:
                    if not isinstance(e, dict):
                        continue
                    item = e.get("item")
                    name = e.get("name") or (item.get("name") if isinstance(item, dict) else None)
                    if name:
                        crumbs.append(re.sub(r"\s+", " ", str(name)).strip())
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(nodes)
    return {"types": types, "aggregate_rating": rating, "breadcrumb": crumbs}


def extract(page, spec: PageSpec, response, settings: dict) -> PageData:
    """Read a loaded Playwright page. `response` is the navigation response (may be None)."""
    js = page.evaluate(EXTRACT_JS, settings.get("quiz_link_patterns", ["quiz"]))
    html = page.content()
    ld = parse_jsonld(html, page.url)
    headers = response.headers if response is not None else {}
    data = PageData(
        spec=spec,
        final_url=page.url,
        status_code=response.status if response is not None else None,
        x_robots_tag=headers.get("x-robots-tag"),
        title=js["title"],
        meta_description=js["meta_description"],
        robots=js["robots"],
        canonical=js["canonical"],
        h1s=[H1(**h) for h in js["h1s"]],
        hreflang=[(c, h) for c, h in js["hreflang"]],
        og_site_name=js["og_site_name"],
        html_lang=js["html_lang"],
        jsonld_types=ld["types"],
        aggregate_rating=ld["aggregate_rating"],
        breadcrumb_schema=ld["breadcrumb"],
        breadcrumb_visible=js["breadcrumb_visible"],
        reviews_visible=js["reviews_visible"],
        review_claim=js["review_claim"],
        word_count=js["word_count"],
        images_total=js["images_total"],
        images_no_alt=js["images_no_alt"],
        quiz_links=js["quiz_links"],
    )
    return data
