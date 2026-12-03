# Agent-Ready Catalogue Kit

Shows how IL MAKIAGE's foundation product data looks to Google and to AI shopping agents, and
generates the fixes. It covers Woke Up Like This Classic, Woke Up Like This Glow and After Party
in the US, UK and DE stores, using public pages only.

It does four things:

1. **Extract** each product page's name, description, price, currency, stock and shades (SKU, GTIN
   where the page's JSON-LD has it, undertone). It also extracts finish, coverage, skin types, rating
   and review count, breadcrumb, the page FAQ and the existing JSON-LD. Return, trial, subscription
   and shipping facts come from each store's `/faq`.
2. **Gap report**: every product × market is checked against schema.org (Google's product variant,
   merchant listing, return and shipping docs), Merchant Center attributes and conversational
   attributes. Each field is marked *present*, *missing* or *inconsistent*.
3. **Generate** `jsonld/<product>-<market>.json`, the Merchant Center supplemental feed and a UCP
   (agentic checkout) checklist.
4. **Report**: `report/index.html` has the headline "X of Y required fields present", the findings,
   before/after JSON-LD with copy buttons, the gap tables, the feed, the UCP checklist, the policy facts
   and the validation results.

## The rule: never invent

Every generated value records the page it came from and how it was read: a CSS selector, a JSON-LD
path or an FAQ question. The sources are in `out/jsonld/*.todo.json` and
`out/feed/supplemental.sources.tsv`. A fact that isn't on any page is left out and listed as TODO,
with the reason. The model layer enforces this: a `Sourced` value can't be created without a
`Source(url, method)`.

The output contains three values that are composed or joined rather than read directly. Each one is
labelled in its source note:

- **Variant name**: the product name, then " - Shade ", then the shade label shown in the picker.
- **GTINs in UK and DE**: those pages show none. They are taken from the US JSON-LD for the identical
  SKU, and the source note says so. Confirm them in Merchant Center.
- **Product-level shipping rate**: the store's standard rate for an order below the free-shipping
  threshold, which a single foundation is in every market.

## Crawl rules

- **Read-only GET.** Every other method (add-to-cart, newsletter, analytics beacons) is answered
  inside the browser with an empty 204 and never reaches the server. The run counts them.
- Nothing is clicked, typed or submitted, and there is no cart and no login. Only the first top-level
  navigation per page is followed.
- **robots.txt** is respected. If it can't be read, nothing is fetched.
- **One page every 2 seconds** at most. The limit can't be set lower.
- Images, fonts and media aren't downloaded.
- User agent: `IL-MAKIAGE-CatalogueKit/1.0`.

## Setup

```bash
python3.12 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python -m playwright install chromium
```

If a Chromium is already installed, set `CHROMIUM_PATH` to its path instead of running the last
command. The crawl uses `HTTPS_PROXY` if it is set.

## Run

```bash
python -m kit run
```

A live run reads 9 product pages and 3 FAQ pages, which takes about 2 minutes. It saves the rendered
HTML to `snapshots/` and writes `out/` and `report/`. To rebuild everything from saved pages without
touching the site:

```bash
python -m kit run --offline snapshots
```

To view the report, serve the folder so the links to `out/` work:

```bash
python -m http.server 8000
```

Then open http://localhost:8000/report/.

## Outputs

| File | What it is |
|---|---|
| `out/jsonld/<product>-<market>.json` | Proposed JSON-LD for each live page: ProductGroup with one Product per shade, Offer, AggregateRating, MerchantReturnPolicy, OfferShippingDetails and BreadcrumbList. |
| `out/jsonld/<product>-<market>.todo.json` | What was left out and why, and the source of every value. |
| `out/feed/supplemental-<us\|uk\|de>.tsv` | Upload files, one per market data source. Columns: id, item_group_id, item_group_title, link, price, availability, gtin, color, variant_option, product_detail (finish, coverage, skin type, undertone, shade depth) and question_and_answer from the page FAQ, plus related_product and document_link. Unknown cells are empty, and an empty cell in a supplemental source changes nothing. |
| `out/feed/supplemental.tsv` | All markets in one file for review, with a `market` column and `TODO(reason)` in the cells that couldn't be filled. |
| `out/feed/supplemental.sources.tsv` | The page URL and method behind every feed value. |
| `out/feed/ucp_checklist.md` | UCP readiness checklist: Merchant Center prerequisites and settings, product restrictions (subscriptions are not eligible), Try Before You Buy (marked "confirm with Google") and feed signals. |
| `report/index.html`, `report/data.json` | The report and its data. |

Feed syntax follows Google's documentation:

- **variant_option**: `Shade:10`, with commas, colons and backslashes escaped.
- **product_detail**: `Section:Attribute:"value"`.
- **question_and_answer**: `"Q":"A", …`, kept within Google's limits of 1000 characters per question
  or answer, 30 pairs and 10000 characters in total. A pair that doesn't fit is **skipped**, never
  cut short.

The item `id` is the SKU shown on the page. It has to match the id in your primary feed.

## How the gap report decides

- **schema.org rows** check the JSON-LD that is on the page today. *Inconsistent* means the markup
  disagrees with the visible page, for example markup availability against the shade's stock flag, or
  the markup price against the shown price. It also covers a markup that is incomplete for some
  variants.
- **Merchant Center and conversational rows** check whether the public page can supply the value,
  because the real feed isn't public.
- **Consistency rows** compare one fact stated in several places: rating and review count across
  markets, and finish or coverage between the bullets, the description and the markup.
- **Generated** shows the same check run on the generated JSON-LD or feed rows.
- **The headline** counts *required* fields on live pages only. Pages that return 404 are listed
  separately.

The field list, with the level and documentation link for each field, is in
`config/requirements.yaml`.

## Validation

`kit/validate.py` checks every generated block offline:

- **Against the official schema.org vocabulary file** (`kit/schemaorg/`):
  - every type and property exists;
  - each property is allowed on its type, following subclasses;
  - enumeration values such as `InStock` belong to the property's range;
  - nested types are accepted where they are used.
- **Against Google's documented required properties** for product variants, merchant listings,
  ratings, return policies and shipping details.

Some things only Google's Rich Results Test or Merchant Center can confirm. The report lists them
under Validation.

## Tests

```bash
python -m pytest
```

There are 66 tests. They run on `tests/fixtures/`: real pages rendered on 3 Dec 2026, trimmed with
`tools/trim_fixture.py` (scripts other than JSON-LD and the shade URL map are removed, along with
styles, images, nav and footer). The tests cover:

- extraction from every live page and the 404 page;
- hand-built edge cases (price formats, error page served with HTTP 200, missing stock data, skin
  type wording, malformed JSON-LD);
- FAQ policy parsing in English and German;
- generated JSON-LD passing validation, TODO instead of invented values, and the GTIN join;
- feed escaping and Q&A limits;
- gap statuses and the UCP checklist;
- the GET-only guard, robots.txt and the rate limit;
- an offline end-to-end run.

To refresh a fixture after the site changes:

```bash
python tools/trim_fixture.py snapshots/wult-classic-us.html tests/fixtures/wult-classic-us.html
```

## Layout

```
config/products.yaml       products, market pages (with where each URL came from), FAQ URLs
config/requirements.yaml   gap-report fields, levels, Google doc links
kit/fetch.py               robots.txt, rate limit, GET-only Playwright fetch
kit/extract/               page.py (product page), jsonld.py (existing markup), policy.py (/faq)
kit/models.py              Pydantic models; Sourced[T] = value + Source(url, method, evidence)
kit/generate/              jsonld.py, feed.py, ucp.py
kit/gaps.py                present / missing / inconsistent, before and after
kit/validate.py            schema.org vocabulary + Google required fields
kit/report.py, templates/  the HTML report
kit/pipeline.py, cli.py    python -m kit run
tests/                     pytest + trimmed real pages
```

## Sources (read 3 Dec 2026)

- Google Search Central:
  [product variants](https://developers.google.com/search/docs/appearance/structured-data/product-variants),
  [merchant listing](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing),
  [product snippet](https://developers.google.com/search/docs/appearance/structured-data/product-snippet),
  [return policy](https://developers.google.com/search/docs/appearance/structured-data/return-policy),
  [shipping policy](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy)
- Merchant Center:
  [product data specification](https://support.google.com/merchants/answer/7052112),
  [conversational attributes](https://support.google.com/merchants/answer/17085370)
- [UCP in Merchant Center](https://developers.google.com/merchant/ucp/guides/overview/merchant-center)
- schema.org vocabulary: `schemaorg-current-https.jsonld` from schema.org
