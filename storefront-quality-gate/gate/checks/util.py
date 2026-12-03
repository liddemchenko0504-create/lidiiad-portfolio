"""Helpers shared by checks."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit, parse_qs

import pycountry

_LANGS = {l.alpha_2 for l in pycountry.languages if hasattr(l, "alpha_2")}
_REGIONS = {c.alpha_2 for c in pycountry.countries}


def valid_hreflang(code: str) -> bool:
    """ISO 639-1 language, optional ISO 3166-1 region (or 4-letter script), or x-default."""
    code = code.strip()
    if code.lower() == "x-default":
        return True
    parts = code.split("-")
    if parts[0].lower() not in _LANGS:
        return False
    if len(parts) == 1:
        return True
    if len(parts) == 2:
        p = parts[1]
        return p.upper() in _REGIONS or (len(p) == 4 and p.isalpha())
    if len(parts) == 3:  # zh-Hant-TW
        return len(parts[1]) == 4 and parts[2].upper() in _REGIONS
    return False


def strip_url(u: str) -> str:
    """Scheme+host+path, no query/fragment, lowercase host."""
    s = urlsplit(u.strip())
    return urlunsplit((s.scheme.lower(), s.netloc.lower(), s.path or "/", "", ""))


def query_params(u: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(u).query)


def short_target(href: str, site_host: str | None) -> str:
    """'/de/faq?country=AT' for same-host targets, 'host/path' otherwise (as in the prototype)."""
    s = urlsplit(href)
    path = (s.path or "/") + (f"?{s.query}" if s.query else "")
    if site_host and s.netloc.lower() == site_host.lower():
        return path
    host = s.netloc.lower().removeprefix("www.")
    return f"{host}{path}"


def store_root(href: str) -> str:
    """The storefront a URL belongs to: host + a 2-letter first path segment if present.
    https://www.ilmakiage.com/de/faq -> ilmakiage.com/de/ ; https://www.ilmakiageca.com/x -> ilmakiageca.com/
    """
    s = urlsplit(href)
    host = s.netloc.lower().removeprefix("www.")
    seg = (s.path or "/").strip("/").split("/")[0]
    if re.fullmatch(r"[a-z]{2}", seg or ""):
        return f"{host}/{seg}/"
    return f"{host}/"


def quote(text: str | None, n: int = 90) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return f"\"{text[:n]}…\"" if len(text) > n else f"\"{text}\""


def fmt_int(n: int | None) -> str:
    return f"{n:,}" if n is not None else "?"


def norm_text(s: str | None) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


GERMAN_WORDS = {
    "und", "mit", "für", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "von",
    "zu", "im", "ist", "nicht", "auf", "bei", "aus", "unser", "unsere", "ihr", "ihre", "deine", "dein",
    "hohen", "produkte", "ansprüchen", "kaufe", "jetzt", "startseite", "bewertungen", "gesicht",
    "lippen", "augen", "farbton", "deckkraft", "über", "oder", "auch", "wie", "sich",
}
ENGLISH_WORDS = {
    "the", "and", "with", "for", "your", "our", "you", "of", "to", "in", "is", "shop", "online",
    "from", "this", "that", "buildable", "coverage", "lightweight", "finish",
}


def lang_score(text: str | None) -> tuple[int, int]:
    """(german hits, english hits) in a text — a cheap language signal for titles/descriptions."""
    words = re.findall(r"[a-zäöüß]+", (text or "").lower())
    de = sum(w in GERMAN_WORDS for w in words) + sum(ch in "äöüß" for ch in (text or "").lower())
    en = sum(w in ENGLISH_WORDS for w in words)
    return de, en
