"""Load and validate config/urls.yaml and config/rules.yaml."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
PAGE_TYPES = {"home", "category", "pdp", "quiz", "guide", "info"}
MARKETS = {"US", "UK", "DE", "AU"}
SEVERITIES = ("High", "Medium", "Low")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class PageSpec:
    id: str
    url: str
    type: str
    market: str
    label: str
    group: str | None = None


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    severity: str
    owner: str
    check: str
    description: str = ""
    site: bool = False  # applies_to: site
    types: frozenset[str] = frozenset()  # empty = all
    markets: frozenset[str] = frozenset()  # empty = all
    params: dict[str, Any] = field(default_factory=dict)

    def applies(self, page: PageSpec) -> bool:
        if self.site:
            return False
        return (not self.types or page.type in self.types) and (
            not self.markets or page.market in self.markets
        )

    @property
    def severity_rank(self) -> int:
        return SEVERITIES.index(self.severity)


@dataclass
class Config:
    pages: list[PageSpec]
    rules: list[Rule]
    settings: dict[str, Any]


def load_pages(path: Path) -> list[PageSpec]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw = data.get("pages", data if isinstance(data, list) else [])
    pages, seen = [], set()
    for i, p in enumerate(raw):
        for key in ("id", "url", "type", "market"):
            if not p.get(key):
                raise ConfigError(f"{path.name}: entry {i} is missing '{key}'")
        if p["id"] in seen:
            raise ConfigError(f"{path.name}: duplicate id '{p['id']}'")
        if p["type"] not in PAGE_TYPES:
            raise ConfigError(f"{path.name}: {p['id']}: type must be one of {sorted(PAGE_TYPES)}")
        if p["market"] not in MARKETS:
            raise ConfigError(f"{path.name}: {p['id']}: market must be one of {sorted(MARKETS)}")
        if not str(p["url"]).startswith(("http://", "https://")):
            raise ConfigError(f"{path.name}: {p['id']}: url must be absolute")
        seen.add(p["id"])
        pages.append(
            PageSpec(
                id=p["id"], url=p["url"], type=p["type"], market=p["market"],
                label=p.get("label") or p["id"], group=p.get("group"),
            )
        )
    return pages


def load_rules(path: Path) -> tuple[list[Rule], dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules, seen = [], set()
    for i, r in enumerate(data.get("rules", [])):
        for key in ("id", "name", "severity", "owner", "check"):
            if not r.get(key):
                raise ConfigError(f"{path.name}: rule {i} is missing '{key}'")
        if r["id"] in seen:
            raise ConfigError(f"{path.name}: duplicate rule id '{r['id']}'")
        if r["severity"] not in SEVERITIES:
            raise ConfigError(f"{path.name}: {r['id']}: severity must be one of {SEVERITIES}")
        seen.add(r["id"])
        applies = r.get("applies_to") or {}
        site = applies == "site"
        if not site and not isinstance(applies, dict):
            raise ConfigError(f"{path.name}: {r['id']}: applies_to must be 'site' or a mapping")
        types = frozenset(applies.get("types", [])) if not site else frozenset()
        markets = frozenset(applies.get("markets", [])) if not site else frozenset()
        if types - PAGE_TYPES:
            raise ConfigError(f"{path.name}: {r['id']}: unknown page types {sorted(types - PAGE_TYPES)}")
        if markets - MARKETS:
            raise ConfigError(f"{path.name}: {r['id']}: unknown markets {sorted(markets - MARKETS)}")
        rules.append(
            Rule(
                id=r["id"], name=r["name"], severity=r["severity"], owner=r["owner"],
                check=r["check"], description=r.get("description", ""), site=site,
                types=types, markets=markets, params=r.get("params") or {},
            )
        )
    return rules, data.get("settings") or {}


def load_config(urls_path: Path | None = None, rules_path: Path | None = None) -> Config:
    from gate.checks import REGISTRY  # noqa: imported here so checks register themselves

    pages = load_pages(urls_path or ROOT / "config" / "urls.yaml")
    rules, settings = load_rules(rules_path or ROOT / "config" / "rules.yaml")
    for rule in rules:
        if rule.check not in REGISTRY:
            raise ConfigError(
                f"rules.yaml: {rule.id} uses check '{rule.check}', which is not registered. "
                f"Known checks: {', '.join(sorted(REGISTRY))}"
            )
        if REGISTRY[rule.check].site != rule.site:
            kind = "sitewide" if REGISTRY[rule.check].site else "per-page"
            raise ConfigError(f"rules.yaml: {rule.id}: check '{rule.check}' is {kind}; fix applies_to")
    return Config(pages=pages, rules=rules, settings=settings)
