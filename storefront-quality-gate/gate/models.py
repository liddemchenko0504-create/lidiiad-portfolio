"""Data passed between fetcher, extractor, checks and storage."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from gate.config import PageSpec

STATUSES = ("pass", "warn", "fail", "na")


@dataclass
class H1:
    text: str
    visible: bool


@dataclass
class PageData:
    """Everything extracted from one page. All fields are JSON-serialisable."""

    spec: PageSpec
    final_url: str | None = None
    status_code: int | None = None
    error: str | None = None  # fetch error, robots.txt disallow, ...
    x_robots_tag: str | None = None
    title: str | None = None
    meta_description: str | None = None
    robots: str | None = None
    canonical: str | None = None
    h1s: list[H1] = field(default_factory=list)
    hreflang: list[tuple[str, str]] = field(default_factory=list)  # (code, href)
    og_site_name: str | None = None
    html_lang: str | None = None
    jsonld_types: list[str] = field(default_factory=list)  # "ItemPage/WebPage" for multi-typed nodes
    aggregate_rating: dict[str, Any] | None = None  # {"ratingValue":..,"reviewCount":..,"ratingCount":..}
    breadcrumb_schema: list[str] = field(default_factory=list)
    breadcrumb_visible: list[str] = field(default_factory=list)
    reviews_visible: int | None = None
    review_claim: str | None = None  # e.g. "over 1 million 5-star reviews"
    word_count: int = 0
    images_total: int = 0
    images_no_alt: int = 0
    quiz_links: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code is not None and self.status_code < 400

    def type_set(self) -> set[str]:
        out = set()
        for t in self.jsonld_types:
            out.update(t.split("/"))
        return out

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("spec")
        d.update(id=self.spec.id, url=self.spec.url, type=self.spec.type,
                 market=self.spec.market, label=self.spec.label, group=self.spec.group)
        d["hreflang"] = [list(x) for x in self.hreflang]
        return d

    @classmethod
    def from_dict(cls, spec: PageSpec, d: dict[str, Any]) -> "PageData":
        keys = set(cls.__dataclass_fields__) - {"spec"}
        kw = {k: d[k] for k in keys if k in d}
        kw["h1s"] = [H1(**h) for h in kw.get("h1s", [])]
        kw["hreflang"] = [tuple(x) for x in kw.get("hreflang", [])]
        return cls(spec=spec, **kw)


@dataclass
class SitemapInfo:
    url: str
    status_code: int | None
    kind: str | None = None  # "sitemapindex" | "urlset"
    lastmods: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class SiteData:
    base_url: str
    robots_txt_status: int | None = None
    robots_sitemaps: list[str] = field(default_factory=list)
    sitemaps: list[SitemapInfo] = field(default_factory=list)
    sitemap_xml_status: int | None = None  # GET {base}/sitemap.xml

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Result:
    status: str
    evidence: str

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"bad status {self.status!r}")


def PASS(e: str) -> Result: return Result("pass", e)  # noqa: E704
def WARN(e: str) -> Result: return Result("warn", e)  # noqa: E704
def FAIL(e: str) -> Result: return Result("fail", e)  # noqa: E704
def NA(e: str = "") -> Result: return Result("na", e)  # noqa: E704


@dataclass
class Context:
    """What a check can see besides its own page."""

    pages: list[PageData]
    site: SiteData
    settings: dict[str, Any]

    def by_id(self, page_id: str) -> PageData | None:
        return next((p for p in self.pages if p.spec.id == page_id), None)

    def same_group(self, page: PageData) -> list[PageData]:
        if not page.spec.group:
            return []
        return [p for p in self.pages if p.spec.group == page.spec.group and p is not page]
