"""Slack alert: only NEW failures, grouped by severity, with page, evidence and owner."""
from __future__ import annotations

import logging
from datetime import datetime

import requests

from gate.config import SEVERITIES, Rule
from gate.engine import SITE_PAGE_ID
from gate.store import Scored

log = logging.getLogger("gate.slack")
ICON = {"High": ":red_circle:", "Medium": ":large_orange_circle:", "Low": ":white_circle:"}


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_message(scored: list[Scored], rules: list[Rule], labels: dict[str, str], urls: dict[str, str],
                  run_started: datetime, baseline: bool, dashboard_url: str | None = None) -> dict:
    """Return a Slack payload {"text": ..., "blocks": [...]}. `text` is also what --dry-run prints."""
    by_id = {r.id: r for r in rules}
    new = [s for s in scored if s.is_new]
    known = sum(1 for s in scored if s.status == "fail" and not s.is_new)
    when = run_started.strftime("%-d %b %Y")
    head = f"*Storefront Quality Gate* · nightly run of {when}"
    link = f"\n<{dashboard_url}|Open the dashboard>" if dashboard_url else ""

    if baseline:
        total = sum(1 for s in scored if s.status == "fail")
        text = (f"{head}\nBaseline run: {total} failures recorded. From the next run on, only new "
                f"failures are posted here.{link}")
        return {"text": text, "blocks": [_section(text)]}

    if not new:
        text = f"{head}\n:white_check_mark: No new failures since the last run. {known} known failures unchanged.{link}"
        return {"text": text, "blocks": [_section(text)]}

    highs = sum(1 for s in new if by_id[s.rule_id].severity == "High")
    title = f"{len(new)} new failure{'s' if len(new) != 1 else ''} since the last run"
    if highs:
        title += f" · {highs} High: release gate is closed"
    lines = [f"{head}\n*{title}*"]
    blocks = [_section(lines[0])]
    for sev in SEVERITIES:
        group = sorted((s for s in new if by_id[s.rule_id].severity == sev), key=lambda s: (s.rule_id, s.page_id))
        if not group:
            continue
        body = [f"{ICON[sev]} *{sev}* ({len(group)})"]
        for s in group:
            rule = by_id[s.rule_id]
            page = "Sitewide" if s.page_id == SITE_PAGE_ID else labels.get(s.page_id, s.page_id)
            if s.page_id in urls:
                page = f"<{urls[s.page_id]}|{_esc(page)}>"
            was = f" (was {s.prev_status})" if s.prev_status and s.prev_status != "na" else ""
            body.append(f"• *{s.rule_id} {_esc(rule.name)}* · {page}{was}\n"
                        f"   {_esc(s.evidence)}\n   Owner: {_esc(rule.owner)}")
        chunk = "\n".join(body)
        lines.append(chunk)
        blocks.append(_section(chunk))
    footer = f"Known failures unchanged: {known}.{link}"
    lines.append(footer)
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": footer}]})
    return {"text": "\n".join(lines), "blocks": blocks}


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}


def post(payload: dict, webhook_url: str, timeout: float = 15) -> bool:
    try:
        r = requests.post(webhook_url, json=payload, timeout=timeout)
        if r.status_code >= 300:
            log.error("Slack webhook returned %s: %s", r.status_code, r.text[:200])
            return False
        return True
    except requests.RequestException as e:
        log.error("Slack webhook failed: %s", e)
        return False
