"""python -m kit run [--offline snapshots/] [--save-snapshots snapshots/] [--out out/] [--report report/]

Exit codes: 0 at least one product page was read · 2 no product page could be read.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from kit.pipeline import ROOT, run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m kit", description="Agent-Ready Catalogue Kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="read the pages, write JSON-LD, feed files and the report")
    r.add_argument("--offline", type=Path, help="read <key>.html/.meta.json snapshots from this folder instead of the site")
    r.add_argument("--save-snapshots", type=Path, default=ROOT / "snapshots",
                   help="where to save the rendered HTML of a live run (default snapshots/)")
    r.add_argument("--out", type=Path, default=ROOT / "out")
    r.add_argument("--report", type=Path, default=ROOT / "report")
    r.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    data = run(offline=args.offline, save=None if args.offline else args.save_snapshots, out=args.out,
               report_dir=args.report)
    live = sum(1 for c in data["cells"] if c["page"].ok)
    if live == 0:
        print("No product page could be read.", file=sys.stderr)
        return 2
    h = data["headline"]
    c = data["crawl"]
    print(f"{live}/{len(data['cells'])} product pages live · required fields present: {h['present_before']}/{h['required']} now, "
          f"{h['present_after']}/{h['required']} with the generated files · {data['todo_count']} TODOs · "
          f"{c['navigations']} page loads, {len(c['blocked'])} non-GET requests blocked · report: {args.report / 'index.html'}")
    return 0
