"""Fetch (or load snapshots) → extract → generate → validate → gap report → write files."""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from kit import USER_AGENT, __version__
from kit.extract import page as page_x
from kit.extract import policy as policy_x
from kit.extract.jsonld import pretty
from kit.fetch import Fetched
from kit.gaps import Ctx, headline, load_requirements, page_gaps
from kit.generate import feed as feed_g
from kit.generate import jsonld as jsonld_g
from kit.generate import ucp as ucp_g
from kit.models import Policy, ProductPage
from kit.validate import RICH_RESULTS_CONFIRM, validate

log = logging.getLogger("kit")
ROOT = Path(__file__).resolve().parent.parent
COUNTRY = {"US": "US", "UK": "GB", "DE": "DE"}


@dataclass
class Target:
    key: str  # snapshot name, e.g. "wult-classic-us" or "faq-us"
    url: str
    kind: str  # "product" | "faq"
    market: str
    product: str | None = None
    label: str | None = None
    url_source: str | None = None


def load_products(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "config" / "products.yaml").read_text(encoding="utf-8"))


def targets(cfg: dict) -> list[Target]:
    out = []
    for p in cfg["products"]:
        for m, spec in p["pages"].items():
            out.append(Target(f"{p['key']}-{m.lower()}", spec["url"], "product", m, p["key"], p["label"], spec["url_source"]))
    for m, mc in cfg["markets"].items():
        out.append(Target(f"faq-{m.lower()}", mc["faq"], "faq", m))
    return out


@dataclass
class CrawlLog:
    started_at: str = ""
    finished_at: str = ""
    duration_s: float = 0
    mode: str = "live"
    navigations: int = 0
    blocked: list[str] = field(default_factory=list)
    robots_status: int | None = None
    pages: list[dict] = field(default_factory=list)


def fetch_all(ts: list[Target], offline: Path | None, save: Path | None, crawl: CrawlLog) -> dict[str, Fetched]:
    got: dict[str, Fetched] = {}
    if offline is not None:
        crawl.mode = f"offline snapshots ({offline.name}/)"
        for t in ts:
            f, meta = offline / f"{t.key}.html", offline / f"{t.key}.meta.json"
            if not f.exists():
                got[t.key] = Fetched(t.url, None, None, "", "no snapshot")
                continue
            m = json.loads(meta.read_text()) if meta.exists() else {}
            got[t.key] = Fetched(t.url, m.get("final_url"), m.get("status", 200), f.read_text(encoding="utf-8"), m.get("error"))
            crawl.pages.append({"key": t.key, "url": t.url, "status": m.get("status"), "fetched_at": m.get("fetched_at")})
        return got
    from kit.fetch import Fetcher

    with Fetcher("https://www.ilmakiage.com") as fx:
        crawl.robots_status = fx.robots.status
        for t in ts:
            r = fx.get(t.url)
            when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            got[t.key] = r
            crawl.pages.append({"key": t.key, "url": t.url, "status": r.status, "error": r.error, "fetched_at": when})
            log.info("%s %s -> %s %s", t.key, t.url, r.status, r.error or "")
            if save is not None and r.html:
                save.mkdir(parents=True, exist_ok=True)
                (save / f"{t.key}.html").write_text(r.html, encoding="utf-8")
                (save / f"{t.key}.meta.json").write_text(json.dumps(
                    {"url": t.url, "final_url": r.final_url, "status": r.status, "error": r.error, "fetched_at": when}, indent=1))
        crawl.navigations, crawl.blocked = fx.navigations, list(fx.blocked)
    return got


def run(offline: Path | None = None, save: Path | None = None, out: Path | None = None,
        report_dir: Path | None = None, config: Path | None = None) -> dict:
    out = out or ROOT / "out"
    report_dir = report_dir or ROOT / "report"
    cfg = load_products(config)
    ts = targets(cfg)
    crawl = CrawlLog(started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    t0 = time.monotonic()
    fetched = fetch_all(ts, offline, save, crawl)
    crawl.finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    crawl.duration_s = round(time.monotonic() - t0, 1)
    fetched_at = {p["key"]: p.get("fetched_at") for p in crawl.pages}

    # --- extract ---------------------------------------------------------------------------------
    policies: dict[str, Policy] = {}
    pages: list[ProductPage] = []
    for t in ts:
        r = fetched[t.key]
        if t.kind == "faq":
            policies[t.market] = policy_x.extract(r.html, market=t.market, url=t.url, status=r.status, error=r.error)
        else:
            pages.append(page_x.extract(r.html, product=t.product, label=t.label, market=t.market, url=t.url,
                                        url_source=t.url_source, status=r.status, final_url=r.final_url, error=r.error,
                                        fetched_at=fetched_at.get(t.key)))

    # --- generate ----------------------------------------------------------------------------------
    for d in ("jsonld", "feed"):
        (out / d).mkdir(parents=True, exist_ok=True)
    for old in (out / "jsonld").glob("*.json"):
        old.unlink()
    gtins = jsonld_g._gtin_index(pages)
    fields, docs = load_requirements()
    cells = []
    all_rows: list[feed_g.Row] = []
    for p in pages:
        pol = policies.get(p.market)
        pol_ok = pol if pol and (pol.return_days or pol.ship_rate) else None
        doc, tr = jsonld_g.build(p, pol_ok, COUNTRY[p.market], pages, cfg["markets"][p.market]["faq"])
        rows = feed_g.rows_for(p, gtins)
        all_rows += rows
        val = validate(doc) if doc else None
        if doc:
            (out / "jsonld" / f"{p.key}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            (out / "jsonld" / f"{p.key}.todo.json").write_text(json.dumps(
                {"page": p.url, "todo": [t.model_dump() for t in tr.todos], "sources": tr.sources}, indent=2,
                ensure_ascii=False) + "\n", encoding="utf-8")
        siblings = [q for q in pages if q.product == p.product]
        gaps = page_gaps(Ctx(page=p, siblings=siblings, doc=doc, rows=rows), fields, docs)
        cells.append({"page": p, "doc": doc, "before": pretty(p.existing.nodes) if p.ok else None,
                      "after": json.dumps(doc, indent=2, ensure_ascii=False) if doc else None,
                      "todos": tr.todos, "sources": tr.sources, "validation": val, "gaps": gaps, "rows": rows})

    files = {}
    for m in cfg["markets"]:
        rows = [r for r in all_rows if r.market == m]
        files[f"feed/supplemental-{m.lower()}.tsv"] = feed_g.upload_tsv(rows)
    files["feed/supplemental.tsv"] = feed_g.review_tsv(all_rows)
    files["feed/supplemental.sources.tsv"] = feed_g.sources_tsv(all_rows)
    checklist = ucp_g.build(pages, policies, cfg["markets"])
    files["feed/ucp_checklist.md"] = ucp_g.markdown(checklist, crawl.finished_at)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")

    hl = headline([c["gaps"] for c in cells])
    data = {
        "version": __version__, "user_agent": USER_AGENT, "crawl": crawl.__dict__, "headline": hl,
        "cells": cells, "policies": policies, "markets": cfg["markets"], "products": cfg["products"],
        "checklist": checklist, "confirm": RICH_RESULTS_CONFIRM, "findings": findings(cells, policies),
        "feed_counts": {m: sum(1 for r in all_rows if r.market == m) for m in cfg["markets"]},
        "feed_preview": feed_preview(all_rows), "todo_count": sum(len(c["todos"]) for c in cells),
    }
    from kit.report import write_report

    write_report(data, report_dir, out)
    return data


def feed_preview(rows: list[feed_g.Row]) -> list[dict]:
    out, seen = [], set()
    for r in rows:
        k = (r.market, r.product)
        if k in seen:
            continue
        seen.add(k)
        out.append({"market": r.market, "product": r.product, "cells": r.values, "todo": r.todo, "notes": r.notes})
    return out


def findings(cells: list[dict], policies: dict[str, Policy]) -> list[dict]:
    """Short list of what matters most, each pointing at the evidence."""
    f: list[dict] = []
    dead = [c["page"] for c in cells if not c["page"].ok]
    if dead:
        f.append({"title": f"{len(dead)} of {len(cells)} product pages don't exist",
                  "body": "; ".join(f"{p.label} {p.market}: {p.error} ({p.url}, URL from {p.url_source})" for p in dead)})
    no_pg = [c["page"] for c in cells if c["page"].ok and not c["page"].existing.product_group and not c["page"].existing.product]
    if no_pg:
        f.append({"title": f"{len(no_pg)} live product pages have no product markup at all",
                  "body": ", ".join(f"{p.label} {p.market}" for p in no_pg) + " carry only an Organization block, "
                          "so Google and agents get no price, stock, shade or rating data from them."})
    seen_products = set()
    for c in cells:
        p = c["page"]
        for g in c["gaps"].gaps:
            if g.status != "inconsistent":
                continue
            if g.group == "Consistency" and g.field.startswith("rating"):
                if p.product in seen_products:
                    continue  # one finding per product, not per market
                seen_products.add(p.product)
                f.append({"title": f"{p.label}: {g.field}", "body": g.evidence.split(" · ")[0], "kind": "inconsistent"})
                continue
            f.append({"title": f"{p.label} {p.market}: {g.field}", "body": g.evidence, "kind": "inconsistent"})
    for m, pol in policies.items():
        for n in pol.ship_notes:
            f.append({"title": f"{m} FAQ: delivery-time copy", "body": n, "kind": "inconsistent"})
    us = policies.get("US")
    for m in ("UK", "DE"):
        pol = policies.get(m)
        if us and us.trial_countries and pol and pol.trial_days:
            f.append({"title": f"Try Before You Buy in {m}?", "kind": "inconsistent",
                      "body": f"US FAQ: \"{us.trial_countries.value}\"; the {m} FAQ describes a {pol.trial_days.value}-day trial."})
    live = [c["page"] for c in cells if c["page"].ok]
    if live and all(not p.skin_types for p in live if p.market != "DE"):
        f.append({"title": "No skin types on the English pages",
                  "body": "US and UK pages say \"for all skin tones\" (shade range), never which skin types the formula suits; "
                          "the DE page says \"für alle Hauttypen\" (all skin types). Skin type stays TODO where it isn't stated."})
    if any(re.fullmatch(r"\d+", s.name.value) for p in live for s in p.shades):
        f.append({"title": "Shades are numbers",
                  "body": "Merchant Center doesn't accept numbers as color. The feed uses variant_option Shade:<n> and leaves color "
                          "as TODO for a merchant-supplied shade name."})
    return f
