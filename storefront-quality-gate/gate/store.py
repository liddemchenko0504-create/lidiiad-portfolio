"""SQLite storage: runs, pages, results — plus first_seen and "new since last run"."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from gate.engine import Row
from gate.models import PageData

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at    TEXT NOT NULL,          -- ISO 8601 UTC
  finished_at   TEXT NOT NULL,
  duration_s    REAL NOT NULL,
  pages_checked INTEGER NOT NULL,
  rules_checked INTEGER NOT NULL,
  base_url      TEXT,
  navigations   INTEGER,
  blocked_requests INTEGER,
  exit_code     INTEGER,
  git_sha       TEXT
);
CREATE TABLE IF NOT EXISTS pages (
  run_id      INTEGER NOT NULL REFERENCES runs(id),
  page_id     TEXT NOT NULL,
  url         TEXT NOT NULL,
  final_url   TEXT,
  status_code INTEGER,
  type        TEXT,
  market      TEXT,
  error       TEXT,
  data_json   TEXT NOT NULL,            -- everything extracted (PageData)
  PRIMARY KEY (run_id, page_id)
);
CREATE TABLE IF NOT EXISTS results (
  run_id     INTEGER NOT NULL REFERENCES runs(id),
  page_id    TEXT NOT NULL,             -- "_site" for sitewide rules
  rule_id    TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('pass','warn','fail','na')),
  evidence   TEXT NOT NULL,
  first_seen TEXT NOT NULL,             -- start of the current unbroken streak of this status
  PRIMARY KEY (run_id, page_id, rule_id)
);
CREATE INDEX IF NOT EXISTS results_rule ON results(rule_id, run_id);
CREATE TABLE IF NOT EXISTS site (
  run_id    INTEGER PRIMARY KEY REFERENCES runs(id),
  data_json TEXT NOT NULL
);
"""


@dataclass
class Scored:
    """A result row with history attached."""

    page_id: str
    rule_id: str
    status: str
    evidence: str
    first_seen: str
    prev_status: str | None  # None = no previous run, or this page/rule wasn't in it
    is_new: bool  # fail now, and not a fail in the previous run (False on the baseline run)


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def last_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()


def results_of(conn: sqlite3.Connection, run_id: int) -> dict[tuple[str, str], sqlite3.Row]:
    rows = conn.execute("SELECT * FROM results WHERE run_id = ?", (run_id,)).fetchall()
    return {(r["page_id"], r["rule_id"]): r for r in rows}


def score(rows: list[Row], conn: sqlite3.Connection, now_iso: str) -> tuple[list[Scored], sqlite3.Row | None]:
    """Attach first_seen / prev_status / is_new by comparing with the latest stored run."""
    prev_run = last_run(conn)
    prev = results_of(conn, prev_run["id"]) if prev_run else {}
    out = []
    for r in rows:
        p = prev.get((r.page_id, r.rule_id))
        first_seen = p["first_seen"] if p is not None and p["status"] == r.status else now_iso
        is_new = prev_run is not None and r.status == "fail" and (p is None or p["status"] != "fail")
        out.append(Scored(r.page_id, r.rule_id, r.status, r.evidence, first_seen,
                          p["status"] if p is not None else None, is_new))
    return out, prev_run


def save_run(conn: sqlite3.Connection, *, started_at: str, finished_at: str, duration_s: float,
             pages: list[PageData], site_json: dict, scored: list[Scored], rules_checked: int,
             base_url: str, navigations: int, blocked: int, exit_code: int, git_sha: str | None) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO runs (started_at, finished_at, duration_s, pages_checked, rules_checked, base_url,"
            " navigations, blocked_requests, exit_code, git_sha) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (started_at, finished_at, duration_s, len(pages), rules_checked, base_url, navigations,
             blocked, exit_code, git_sha),
        )
        run_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?)",
            [(run_id, p.spec.id, p.spec.url, p.final_url, p.status_code, p.spec.type, p.spec.market,
              p.error, json.dumps(p.to_dict(), ensure_ascii=False)) for p in pages],
        )
        conn.executemany(
            "INSERT INTO results VALUES (?,?,?,?,?,?)",
            [(run_id, s.page_id, s.rule_id, s.status, s.evidence, s.first_seen) for s in scored],
        )
        conn.execute("INSERT INTO site VALUES (?,?)", (run_id, json.dumps(site_json, ensure_ascii=False)))
    return run_id


def history(conn: sqlite3.Connection, limit: int = 30) -> tuple[list[dict], dict[str, list[dict]]]:
    """Last `limit` runs (oldest first) and per-rule status counts for each of them."""
    runs = conn.execute(
        "SELECT id, started_at, duration_s FROM runs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()[::-1]
    if not runs:
        return [], {}
    ids = [r["id"] for r in runs]
    q = (f"SELECT run_id, rule_id, status, COUNT(*) n FROM results WHERE run_id IN "
         f"({','.join('?' * len(ids))}) GROUP BY run_id, rule_id, status")
    counts: dict[tuple[int, str], dict[str, int]] = {}
    for row in conn.execute(q, ids):
        counts.setdefault((row["run_id"], row["rule_id"]), {})[row["status"]] = row["n"]
    rules = sorted({k[1] for k in counts})
    per_rule = {
        rule: [{"run_id": r["id"], "started_at": r["started_at"],
                **{s: counts.get((r["id"], rule), {}).get(s, 0) for s in ("pass", "warn", "fail", "na")}}
               for r in runs]
        for rule in rules
    }
    return [dict(r) for r in runs], per_rule
