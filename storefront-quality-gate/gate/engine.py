"""Apply rules.yaml to extracted pages."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from gate.checks import REGISTRY
from gate.config import Rule
from gate.models import NA, Context, FAIL, PageData, SiteData

log = logging.getLogger("gate.engine")
SITE_PAGE_ID = "_site"


@dataclass
class Row:
    page_id: str
    rule_id: str
    status: str
    evidence: str


def evaluate(rules: list[Rule], pages: list[PageData], site: SiteData, settings: dict) -> list[Row]:
    ctx = Context(pages=pages, site=site, settings=settings)
    rows: list[Row] = []
    for rule in rules:
        fn = REGISTRY[rule.check]
        if rule.site:
            res = _safe(lambda: fn.fn(rule.params, ctx), rule.id, SITE_PAGE_ID)
            rows.append(Row(SITE_PAGE_ID, rule.id, res.status, res.evidence))
            continue
        for page in pages:
            if not rule.applies(page.spec):
                res = NA("")
            elif not page.ok and not fn.handles_errors:
                res = NA("Not checked: page did not load" + (f" ({page.error})" if page.error else
                                                             f" (HTTP {page.status_code})"))
            else:
                res = _safe(lambda: fn.fn(page, rule.params, ctx), rule.id, page.spec.id)
            rows.append(Row(page.spec.id, rule.id, res.status, res.evidence))
    return rows


def _safe(call, rule_id: str, page_id: str):
    """A crashing check is reported as a failure of that check, not a crashed run."""
    try:
        return call()
    except Exception as e:  # pragma: no cover - defensive
        log.exception("check %s on %s crashed", rule_id, page_id)
        return FAIL(f"Check crashed: {type(e).__name__}: {e}")
