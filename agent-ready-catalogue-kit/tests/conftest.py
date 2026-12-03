"""Fixtures are real rendered pages from 3 Dec 2026, trimmed (scripts other than JSON-LD and the
shade URL map, styles, images, nav and footer removed) by the snapshot-trim step described in the README."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"

from kit.extract import page as page_x  # noqa: E402
from kit.extract import policy as policy_x  # noqa: E402

PAGES = {
    "wult-classic-us": ("wult-classic", "Woke Up Like This Classic", "US", "https://www.ilmakiage.com/im212-600000-woke-up-like-this"),
    "wult-glow-us": ("wult-glow", "Woke Up Like This Glow", "US", "https://www.ilmakiage.com/im212-220000-woke-up-like-this"),
    "after-party-us": ("after-party", "After Party", "US", "https://www.ilmakiage.com/face/foundation-bff/212-88105-after-party"),
    "wult-classic-uk": ("wult-classic", "Woke Up Like This Classic", "UK", "https://www.ilmakiage.com/uk/im212-600000-woke-up-like-this"),
    "wult-classic-de": ("wult-classic", "Woke Up Like This Classic", "DE", "https://www.ilmakiage.com/de/im212-600000-woke-up-like-this"),
    "wult-glow-uk": ("wult-glow", "Woke Up Like This Glow", "UK", "https://www.ilmakiage.com/uk/im212-220000-woke-up-like-this"),
}
FAQS = {"US": "https://www.ilmakiage.com/faq", "UK": "https://www.ilmakiage.com/uk/faq", "DE": "https://www.ilmakiage.com/de/faq"}


def html(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def page(key: str):
    product, label, market, url = PAGES[key]
    status = 404 if key == "wult-glow-uk" else 200
    return page_x.extract(html(key), product=product, label=label, market=market, url=url,
                          url_source="test fixture", status=status)


@lru_cache(maxsize=None)
def policy(market: str):
    return policy_x.extract(html(f"faq-{market.lower()}"), market=market, url=FAQS[market], status=200)


@pytest.fixture
def classic_us():
    return page("wult-classic-us")


@pytest.fixture
def all_pages():
    return [page(k) for k in PAGES]
