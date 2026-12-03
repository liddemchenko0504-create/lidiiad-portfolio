"""Command line: python -m gate run [--dry-run] ...

Exit codes:
  0  no new High-severity failure (or a dry run / baseline run without one)
  1  at least one NEW High-severity failure since the last stored run (blocks a release)
  2  configuration error, or the crawl could not load any page
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from gate import report, slack, store
from gate.config import ROOT, ConfigError, load_config
from gate.engine import evaluate

log = logging.getLogger("gate")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m gate", description="Storefront Quality Gate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="crawl, check, store, report and alert")
    r.add_argument("--dry-run", action="store_true",
                   help="crawl and check, print the Slack message; don't write the database, "
                        "don't post to Slack, don't touch dashboard/results.json (unless --out is given)")
    r.add_argument("--only", help="comma-separated page ids to check (implies --dry-run)")
    r.add_argument("--db", type=Path, default=ROOT / "data" / "gate.sqlite")
    r.add_argument("--out", type=Path, default=None, help="results.json path (default dashboard/results.json)")
    r.add_argument("--urls", type=Path, default=None, help="default config/urls.yaml")
    r.add_argument("--rules", type=Path, default=None, help="default config/rules.yaml")
    r.add_argument("--interval", type=float, default=2.0, help="seconds between page fetches (min 2)")
    r.add_argument("--offline", type=Path, default=None,
                   help="serve pages from <dir>/<page_id>.html and robots/sitemaps from <dir>/site/ "
                        "(for tests and demos; no network)")
    r.add_argument("--save-html", type=Path, default=None,
                   help="also save each page's rendered HTML to <dir>/<page_id>.html (for new test fixtures)")
    r.add_argument("--no-slack", action="store_true", help="never post to Slack, print instead")
    r.add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("validate", help="check config/urls.yaml and config/rules.yaml and exit")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    except ImportError:  # pragma: no cover
        pass
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    try:
        cfg = load_config(getattr(args, "urls", None), getattr(args, "rules", None))
    except (ConfigError, OSError) as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    if args.cmd == "validate":
        print(f"OK: {len(cfg.pages)} pages, {len(cfg.rules)} rules")
        return 0
    return run(args, cfg)


def run(args, cfg) -> int:
    from gate.fetcher import Crawler  # imported late so `validate` works without Playwright

    specs = cfg.pages
    dry = args.dry_run
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        unknown = wanted - {p.id for p in specs}
        if unknown:
            print(f"Unknown page ids: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        specs = [p for p in specs if p.id in wanted]
        if not dry:
            log.info("--only checks a subset of pages, so this run is not stored (dry run)")
        dry = True

    base_url = os.environ.get("SITE_BASE_URL") or _origin(specs[0].url)
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    crawler = Crawler(base_url, cfg.settings, interval=max(args.interval, 2.0) if not args.offline else 0,
                      offline_dir=args.offline, save_html=args.save_html)
    max_children = next((r.params.get("max_child_sitemaps", 20) for r in cfg.rules if r.check == "sitemap_current"), 20)
    pages, site = crawler.run(specs, max_children=max_children)
    loaded = sum(1 for p in pages if p.ok)
    log.info("loaded %d/%d pages; %d navigations; %d non-GET requests blocked",
             loaded, len(pages), crawler.navigations, len(crawler.blocked))
    if loaded == 0:
        print("No page could be loaded; nothing stored. First error: "
              + next((p.error or f"HTTP {p.status_code}" for p in pages), "?"), file=sys.stderr)
        return 2

    rows = evaluate(cfg.rules, pages, site, cfg.settings)
    finished = datetime.now(timezone.utc)
    duration = round(time.monotonic() - t0, 1)

    conn = store.connect(args.db)
    scored, prev_run = store.score(rows, conn, _iso(started))
    severity = {r.id: r.severity for r in cfg.rules}
    new_high = [s for s in scored if s.is_new and severity[s.rule_id] == "High"]
    exit_code = 1 if new_high else 0

    labels = {p.id: p.label for p in cfg.pages}
    urls = {p.id: p.url for p in cfg.pages}
    payload = slack.build_message(scored, cfg.rules, labels, urls, started, baseline=prev_run is None,
                                  dashboard_url=os.environ.get("DASHBOARD_URL") or None)

    run_info = {
        "started_at": _iso(started), "finished_at": _iso(finished), "duration_s": duration,
        "pages_checked": len(pages), "pages_loaded": loaded, "rules_checked": len(cfg.rules),
        "base_url": base_url, "navigations": crawler.navigations, "blocked_requests": len(crawler.blocked),
        "dry_run": dry, "baseline": prev_run is None,
    }
    if not dry:
        run_info["id"] = store.save_run(
            conn, started_at=_iso(started), finished_at=_iso(finished), duration_s=duration, pages=pages,
            site_json=site.to_dict(), scored=scored, rules_checked=len(cfg.rules), base_url=base_url,
            navigations=crawler.navigations, blocked=len(crawler.blocked), exit_code=exit_code,
            git_sha=os.environ.get("GITHUB_SHA"),
        )
    runs, hist = store.history(conn, 30)
    if dry:  # show the unsaved run at the end of the history strip
        runs, hist = _append_current(runs, hist, scored, run_info)
    prev = dict(prev_run) if prev_run else None

    out = args.out or (None if dry else ROOT / "dashboard" / "results.json")
    if out:
        data = report.build(run=run_info, previous_run=prev, rules=cfg.rules, pages=pages, site=site,
                            scored=scored, history_runs=runs, history=hist, slack_text=payload["text"],
                            exit_code=exit_code)
        report.write(data, out)
        log.info("wrote %s", out)

    webhook = os.environ.get("SLACK_WEBHOOK_URL")
    if dry or args.no_slack or not webhook:
        why = "dry run" if dry else ("--no-slack" if args.no_slack else "SLACK_WEBHOOK_URL not set")
        print(f"\n--- Slack message (not posted: {why}) ---\n{payload['text']}\n---")
    else:
        slack.post(payload, webhook)

    fails = sum(1 for s in scored if s.status == "fail")
    warns = sum(1 for s in scored if s.status == "warn")
    new = sum(1 for s in scored if s.is_new)
    print(f"Run {'(dry) ' if dry else ''}{run_info['started_at']}: {len(pages)} pages, {fails} failures, "
          f"{warns} warnings, {new} new failures ({len(new_high)} High) in {duration}s -> exit {exit_code}")
    return exit_code


def _origin(url: str) -> str:
    from urllib.parse import urlsplit
    s = urlsplit(url)
    return f"{s.scheme}://{s.netloc}"


def _append_current(runs, hist, scored, run_info):
    runs = (runs + [{"id": None, "started_at": run_info["started_at"], "duration_s": run_info["duration_s"]}])[-30:]
    out = {}
    for rule in sorted({s.rule_id for s in scored} | set(hist)):
        counts = {k: 0 for k in ("pass", "warn", "fail", "na")}
        for s in scored:
            if s.rule_id == rule:
                counts[s.status] += 1
        out[rule] = (hist.get(rule, []) + [{"run_id": None, "started_at": run_info["started_at"], **counts}])[-30:]
    return runs, out
