"""report/index.html (static, self-contained apart from Google Fonts) + report/data.json."""
from __future__ import annotations

import json
import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
STATUS_LABEL = {"present": "Present", "missing": "Missing", "inconsistent": "Inconsistent", "n/a": "n/a", None: "—"}


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["status"] = lambda s: STATUS_LABEL.get(s, s)
    env.filters["num"] = lambda n: f"{n:,}" if isinstance(n, int) else n
    env.filters["stclass"] = lambda s: {"ok": "ok", "todo": "todo", "not eligible": "notelig", "confirm with Google": "confirm",
                                        "not seen": "notseen", "check": "check"}.get(s, "todo")
    env.filters["pct"] = lambda a, b: f"{(100 * a / b):.0f}%" if b else "—"
    return env


def write_report(data: dict, report_dir: Path, out_dir: Path) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    rel_out = os.path.relpath(out_dir, report_dir)
    html = _env().get_template("report.html.j2").render(**data, out=rel_out)
    path = report_dir / "index.html"
    path.write_text(html, encoding="utf-8")
    summary = {
        "generated_at": data["crawl"]["finished_at"], "headline": data["headline"], "crawl": {
            k: v for k, v in data["crawl"].items() if k != "blocked"} | {"blocked_count": len(data["crawl"]["blocked"])},
        "cells": [{"product": c["page"].product, "market": c["page"].market, "url": c["page"].url,
                   "status": c["page"].status, "error": c["page"].error,
                   "gaps": [g.model_dump() for g in c["gaps"].gaps],
                   "todo": [t.model_dump() for t in c["todos"]],
                   "validation": c["validation"]} for c in data["cells"]],
        "findings": data["findings"],
    }
    (report_dir / "data.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return path
