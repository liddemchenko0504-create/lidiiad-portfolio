"""Storage (first_seen / new since last run), Slack message, exit codes, --dry-run and crawl safety."""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from gate.cli import main
from gate.config import load_config
from gate.engine import Row
from gate.fetcher import Crawler, RateLimiter
from gate.slack import build_message
from gate.store import connect, score
from tests.conftest import BASE, FIX, make_spec

PAGES = [
    {"id": "home-us", "url": f"{BASE}/", "type": "home", "market": "US", "label": "Home US", "fixture": "home_de.html"},
    {"id": "cat-uk", "url": f"{BASE}/uk/face/foundation-bff", "type": "category", "market": "UK",
     "label": "Fdn cat. UK", "fixture": "category_good.html"},
    {"id": "pdp-classic-us", "url": f"{BASE}/im212-600000-woke-up-like-this", "type": "pdp", "market": "US",
     "label": "WULT Classic US", "group": "pdp-wult-classic", "fixture": "pdp_good.html"},
    {"id": "quiz-us", "url": f"{BASE}/powermatch-2-0-quiz-TBYB", "type": "quiz", "market": "US",
     "label": "Quiz US", "fixture": "quiz.html"},
]


@pytest.fixture
def site(tmp_path, monkeypatch):
    """An offline storefront in tmp_path plus a urls.yaml pointing at it."""
    off = tmp_path / "offline"
    shutil.copytree(FIX / "site", off / "site")
    for p in PAGES:
        shutil.copy(FIX / p["fixture"], off / f"{p['id']}.html")
    urls = tmp_path / "urls.yaml"
    urls.write_text(yaml.safe_dump({"pages": [{k: v for k, v in p.items() if k != "fixture"} for p in PAGES]}))
    for var in ("SLACK_WEBHOOK_URL", "DASHBOARD_URL"):
        monkeypatch.setenv(var, "")
    monkeypatch.setenv("SITE_BASE_URL", BASE)

    def run(*extra):
        return main(["run", "--offline", str(off), "--urls", str(urls), "--db", str(tmp_path / "gate.sqlite"),
                     "--out", str(tmp_path / "results.json"), *extra])
    return off, tmp_path, run


def test_nightly_cycle_first_seen_new_and_exit_codes(site, capsys):
    off, tmp, run = site

    # 1) baseline: nothing is "new", exit 0
    assert run() == 0
    out = capsys.readouterr().out
    assert "Baseline run:" in out
    first = json.loads((tmp / "results.json").read_text())
    assert first["run"]["baseline"] is True
    assert not any(r["is_new"] for r in first["results"])
    started_1 = first["run"]["started_at"]

    time.sleep(1.1)  # distinct timestamps
    # 2) regression: the UK category becomes noindex -> new High failure -> exit 1
    shutil.copy(FIX / "category_bad.html", off / "cat-uk.html")
    assert run() == 1
    out = capsys.readouterr().out
    assert "High" in out and "R02 Commercial pages are indexable" in out and "Fdn cat. UK" in out
    assert "robots=NOINDEX,FOLLOW" in out and "Owner: SEO" in out and "(was pass)" in out
    second = json.loads((tmp / "results.json").read_text())
    r02 = next(r for r in second["results"] if r["rule"] == "R02" and r["page"] == "cat-uk")
    assert r02["is_new"] and r02["prev_status"] == "pass" and r02["first_seen"] == second["run"]["started_at"]
    # an unchanged failure keeps its original first_seen
    r04 = next(r for r in second["results"] if r["rule"] == "R04" and r["page"] == "home-us")
    assert r04["status"] == "fail" and not r04["is_new"] and r04["first_seen"] == started_1
    # history has both runs
    assert len(second["history"]["runs"]) == 2
    assert [h["fail"] for h in second["history"]["rules"]["R02"]] == [0, 1]

    # 3) same state again: no new failures, exit 0
    assert run() == 0
    assert "No new failures since the last run." in capsys.readouterr().out

    # 4) dry run: same comparison, nothing written to the database
    shutil.copy(FIX / "category_good.html", off / "cat-uk.html")
    shutil.copy(FIX / "pdp_bad.html", off / "pdp-classic-us.html")  # R08/R09 regress: High
    n_runs = sqlite3.connect(tmp / "gate.sqlite").execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    assert run("--dry-run") == 1
    out = capsys.readouterr().out
    assert "not posted: dry run" in out and "R08 Product schema on product pages" in out
    assert sqlite3.connect(tmp / "gate.sqlite").execute("SELECT COUNT(*) FROM runs").fetchone()[0] == n_runs


def test_results_json_shape(site):
    _, tmp, run = site
    run()
    data = json.loads((tmp / "results.json").read_text())
    assert {"run", "rules", "pages", "results", "history", "slack", "site"} <= set(data)
    assert {"started_at", "finished_at", "duration_s"} <= set(data["run"])
    assert len(data["rules"]) == 17
    assert len(data["results"]) == 13 * 4 + 4  # page rules x pages + sitewide rules
    assert {r["page"] for r in data["results"] if r["rule"] in ("R14", "R15", "R16", "R17")} == {"_site"}


def test_config_error_exit_2(tmp_path, capsys):
    bad = tmp_path / "rules.yaml"
    bad.write_text("rules:\n  - {id: R99, name: x, severity: High, owner: x, check: does_not_exist}\n")
    assert main(["run", "--rules", str(bad)]) == 2
    assert "not registered" in capsys.readouterr().err


# --- Slack ----------------------------------------------------------------------------------------
def _scored(rows, prev=None):
    conn = connect(":memory:")
    if prev is not None:
        conn.execute("INSERT INTO runs (started_at, finished_at, duration_s, pages_checked, rules_checked)"
                     " VALUES ('t0','t0',1,1,1)")
        conn.executemany("INSERT INTO results VALUES (1,?,?,?,?, 't0')",
                         [(r.page_id, r.rule_id, r.status, r.evidence) for r in prev])
    return score(rows, conn, "t1")[0]


def test_slack_groups_new_failures_by_severity():
    cfg = load_config()
    prev = [Row("cat-uk", "R02", "pass", ""), Row("cat-uk", "R13", "pass", ""), Row("cat-uk", "R04", "fail", "x")]
    now = [Row("cat-uk", "R02", "fail", "robots=NOINDEX,FOLLOW"), Row("cat-uk", "R13", "fail", "9 of 10"),
           Row("cat-uk", "R04", "fail", "x"), Row("_site", "R16", "fail", "/sitemap.xml returns 404")]
    msg = build_message(_scored(now, prev), cfg.rules, {"cat-uk": "Fdn cat. UK"}, {"cat-uk": f"{BASE}/uk/x"},
                        datetime(2026, 12, 4, tzinfo=timezone.utc), baseline=False,
                        dashboard_url="https://example.test/dash")
    t = msg["text"]
    assert "3 new failures since the last run · 1 High: release gate is closed" in t
    assert t.index("*High*") < t.index("*Medium*") < t.index("*Low*")
    assert "R16 Sitemap is current* · Sitewide" in t
    assert "R04" not in t  # unchanged failure is not repeated
    assert "Known failures unchanged: 1." in t and "<https://example.test/dash|Open the dashboard>" in t
    assert msg["blocks"][0]["type"] == "section"


def test_slack_no_new_failures():
    cfg = load_config()
    rows = [Row("cat-uk", "R04", "fail", "x")]
    msg = build_message(_scored(rows, rows), cfg.rules, {}, {}, datetime(2026, 12, 4, tzinfo=timezone.utc),
                        baseline=False)
    assert "No new failures since the last run. 1 known failures unchanged." in msg["text"]


# --- crawl safety ---------------------------------------------------------------------------------
def test_only_get_requests_leave_the_browser(tmp_path):
    shutil.copy(FIX / "post_on_load.html", tmp_path / "beacon.html")
    crawler = Crawler(BASE, {"quiz_link_patterns": ["quiz"]}, offline_dir=tmp_path)
    pages, _ = crawler.run([make_spec(id="beacon", url=f"{BASE}/beacon", type="info")])
    methods = {b.split()[0] for b in crawler.blocked}
    assert methods == {"POST"}
    assert any("/checkout/cart/add" in b for b in crawler.blocked)
    assert any("/newsletter/subscriber/new" in b for b in crawler.blocked)  # form.submit() was stopped
    assert pages[0].h1s[0].text == "Beacon test"


def test_robots_txt_is_respected(tmp_path):
    shutil.copytree(FIX / "site", tmp_path / "site")
    shutil.copy(FIX / "pdp_good.html", tmp_path / "private.html")
    crawler = Crawler(BASE, {}, offline_dir=tmp_path)
    pages, _ = crawler.run([make_spec(id="private", url=f"{BASE}/private-page", type="info")])
    assert pages[0].error == "Disallowed by robots.txt"
    assert crawler.navigations == 0


def test_rate_limiter_spaces_requests():
    rl = RateLimiter(0.3)
    t0 = time.monotonic()
    for _ in range(3):
        rl.wait()
    assert time.monotonic() - t0 >= 0.6


def test_cli_enforces_minimum_interval():
    from gate.cli import parse_args
    assert max(parse_args(["run", "--interval", "0.1"]).interval, 2.0) == 2.0


def test_user_agent():
    from gate import USER_AGENT
    from gate.fetcher import Http
    assert USER_AGENT == "IL-MAKIAGE-QualityGate/1.0"
    assert Http(RateLimiter(0)).session.headers["User-Agent"] == USER_AGENT


def test_run_workflow_url_from_github_actions(monkeypatch):
    from gate.report import run_workflow_url
    monkeypatch.delenv("RUN_WORKFLOW_URL", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "owner/repo/.github/workflows/storefront-quality-gate.yml@refs/heads/main")
    assert run_workflow_url() == "https://github.com/owner/repo/actions/workflows/storefront-quality-gate.yml"
    monkeypatch.setenv("RUN_WORKFLOW_URL", "https://example.test/run")
    assert run_workflow_url() == "https://example.test/run"
