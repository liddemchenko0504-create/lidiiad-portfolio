"""Build dashboard/results.json."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from gate.config import Rule
from gate.models import PageData, SiteData
from gate.store import Scored


def build(*, run: dict[str, Any], previous_run: dict[str, Any] | None, rules: list[Rule],
          pages: list[PageData], site: SiteData, scored: list[Scored],
          history_runs: list[dict], history: dict[str, list[dict]], slack_text: str,
          exit_code: int) -> dict[str, Any]:
    return {
        "schema": 1,
        "run": run,
        "previous_run": previous_run,
        "exit_code": exit_code,
        "rules": [
            {"id": r.id, "name": r.name, "severity": r.severity, "owner": r.owner,
             "description": r.description, "scope": "site" if r.site else "page",
             "types": sorted(r.types), "markets": sorted(r.markets)}
            for r in rules
        ],
        "pages": [p.to_dict() for p in pages],
        "site": site.to_dict(),
        "results": [
            {"rule": s.rule_id, "page": s.page_id, "status": s.status, "evidence": s.evidence,
             "first_seen": s.first_seen, "prev_status": s.prev_status, "is_new": s.is_new}
            for s in scored
        ],
        "history": {"runs": history_runs, "rules": history},
        "slack": slack_text,
    }


def write(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
