"""Pydantic models. The core rule lives here: a fact is a `Sourced` value, and a Sourced value
cannot be built without a Source (the page URL plus how the value was found). Generators only
read Sourced values; anything else is written as TODO."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")
Market = Literal["US", "UK", "DE"]


class Source(BaseModel):
    model_config = ConfigDict(frozen=True)

    url: str
    method: str  # e.g. "jsonld:ProductGroup.hasVariant[sku=212-66010].gtin", "dom:div.prod-description"
    evidence: str | None = None  # the quoted text the value was read from, when useful

    @field_validator("url", "method")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("a Source needs a url and a method")
        return v

    def label(self) -> str:
        return f"{self.url} · {self.method}"


class Sourced(BaseModel, Generic[T]):
    value: T
    source: Source


def S(value, url: str, method: str, evidence: str | None = None) -> Sourced:
    """Shorthand used by the extractors."""
    return Sourced(value=value, source=Source(url=url, method=method, evidence=evidence))


class Shade(BaseModel):
    name: Sourced[str]  # as shown in the shade picker, e.g. "10"
    option_id: str | None = None  # Magento option id joining the picker to SKU data
    sku: Sourced[str] | None = None
    gtin: Sourced[str] | None = None
    undertone: Sourced[str] | None = None
    tone_group: Sourced[str] | None = None
    hex: str | None = None
    in_stock: Sourced[bool] | None = None
    try_at_home: Sourced[bool] | None = None
    url: Sourced[str] | None = None
    image: Sourced[str] | None = None
    markup_color: Sourced[str] | None = None  # "Shade 10" in existing JSON-LD
    markup_availability: Sourced[str] | None = None
    markup_price: Sourced[Decimal] | None = None


class QA(BaseModel):
    question: str
    answer: str
    source: Source


class Rating(BaseModel):
    value: Decimal | None = None
    count: int | None = None
    best: Decimal | None = None
    source: Source


class ExistingMarkup(BaseModel):
    """What the page already tells Google in JSON-LD."""

    types: list[str] = Field(default_factory=list)
    nodes: list[dict[str, Any]] = Field(default_factory=list)  # the raw JSON-LD nodes (for "before")
    product_group: dict[str, Any] | None = None
    product: dict[str, Any] | None = None
    variants: dict[str, dict[str, Any]] = Field(default_factory=dict)  # sku -> Product node
    breadcrumb: list[str] = Field(default_factory=list)
    faq: list[QA] = Field(default_factory=list)
    aggregate_rating: dict[str, Any] | None = None
    fields: list[str] = Field(default_factory=list)  # property paths present, e.g. "ProductGroup.hasVariant.offers.price"


class Policy(BaseModel):
    """Return / trial / shipping facts from the market's /faq page."""

    market: Market
    url: str
    status: int | None = None
    return_days: Sourced[int] | None = None
    free_returns: Sourced[bool] | None = None
    return_by_mail: Sourced[bool] | None = None
    in_store_returns: Sourced[bool] | None = None
    international_returns: Sourced[str] | None = None
    trial_days: Sourced[int] | None = None  # Try Before You Buy
    trial_charge: Sourced[str] | None = None
    trial_countries: Sourced[str] | None = None
    auto_replenishment: Sourced[str] | None = None
    prepaid_plan: Sourced[str] | None = None
    return_label: Sourced[str] | None = None  # "download and print" etc.
    ship_free_over: Sourced[Decimal] | None = None  # order value from which standard shipping is free
    ship_rate: Sourced[Decimal] | None = None  # standard rate below that threshold
    ship_transit: Sourced[tuple[int, int]] | None = None  # (min, max) business days
    ship_notes: list[str] = Field(default_factory=list)  # copy problems worth a human look
    shipping: list[QA] = Field(default_factory=list)
    relevant_qas: list[QA] = Field(default_factory=list)  # every return/trial/shipping Q&A, for the report


class ProductPage(BaseModel):
    product: str
    label: str
    market: Market
    url: str
    url_source: str
    status: int | None = None
    final_url: str | None = None
    error: str | None = None
    fetched_at: str | None = None

    # identity and copy
    html_lang: str | None = None
    canonical: str | None = None
    hreflang: dict[str, str] = Field(default_factory=dict)
    name: Sourced[str] | None = None  # visible H1
    markup_name: Sourced[str] | None = None
    item_group_id: Sourced[str] | None = None
    description: Sourced[str] | None = None
    meta_description: Sourced[str] | None = None
    image: Sourced[str] | None = None
    brand: Sourced[str] | None = None

    # commerce
    price: Sourced[Decimal] | None = None
    currency: Sourced[str] | None = None
    availability: Sourced[str] | None = None  # "InStock" / "OutOfStock" (any shade in stock)
    shades: list[Shade] = Field(default_factory=list)

    # attributes
    finish: Sourced[str] | None = None
    coverage: Sourced[str] | None = None
    mentions: dict[str, list[Sourced[str]]] = Field(default_factory=dict)  # every place finish/coverage is stated
    features: list[str] = Field(default_factory=list)  # the product's bullet list as shown
    skin_types: list[Sourced[str]] = Field(default_factory=list)
    form: Sourced[str] | None = None
    size: Sourced[str] | None = None

    # social proof, navigation, content
    rating: Rating | None = None
    breadcrumb: list[Sourced[str]] = Field(default_factory=list)
    breadcrumb_links: list[str | None] = Field(default_factory=list)
    faq: list[QA] = Field(default_factory=list)
    subscription_on_page: Sourced[str] | None = None  # Auto-Replenishment / subscribe wording on the page
    trial_on_page: Sourced[str] | None = None  # Try Before You Buy wording on the page
    pdf_links: list[str] = Field(default_factory=list)
    restriction_hits: dict[str, Sourced[str]] = Field(default_factory=dict)  # UCP restriction wording seen on the page

    existing: ExistingMarkup = Field(default_factory=ExistingMarkup)

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and self.status < 400

    @property
    def key(self) -> str:
        return f"{self.product}-{self.market.lower()}"


Status = Literal["present", "missing", "inconsistent", "n/a"]


class Gap(BaseModel):
    group: str  # "schema.org" | "Merchant Center" | "Conversational"
    field: str
    level: str  # "required" | "recommended" | "optional"
    status: Status
    evidence: str
    after: Status | None = None  # status in the generated output
    after_note: str = ""
    doc: str | None = None


class PageGaps(BaseModel):
    product: str
    market: Market
    url: str
    page_status: int | None
    gaps: list[Gap] = Field(default_factory=list)


class Todo(BaseModel):
    where: str  # "jsonld/wult-classic-uk.json" | "feed/supplemental.tsv"
    field: str
    reason: str
