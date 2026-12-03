import json

import pytest
from conftest import page, policy

from kit.generate import feed, jsonld as gen
from kit.validate import check_google, check_vocabulary, validate


def all_pages():
    return [page(k) for k in ("wult-classic-us", "wult-glow-us", "after-party-us", "wult-classic-uk", "wult-classic-de", "wult-glow-uk")]


def build(key, market, country):
    p = page(key)
    return gen.build(p, policy(market), country, all_pages(), f"https://www.ilmakiage.com/{market.lower()}/faq")


def group(doc):
    return doc["@graph"][0]


# --- JSON-LD ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("key,market,country", [("wult-classic-us", "US", "US"), ("wult-glow-us", "US", "US"),
                                                ("after-party-us", "US", "US"), ("wult-classic-uk", "UK", "GB"),
                                                ("wult-classic-de", "DE", "DE")])
def test_generated_jsonld_is_valid_schema_org(key, market, country):
    doc, _ = build(key, market, country)
    res = validate(doc)
    assert res["vocabulary"] == []
    assert [i for i in res["google"] if i["level"] == "error"] == []


def test_uk_gets_variants_offers_and_joined_gtin():
    doc, tr = build("wult-classic-uk", "UK", "GB")
    g = group(doc)
    assert g["@type"] == "ProductGroup" and g["productGroupID"] == "IM212-600000"
    v = next(v for v in g["hasVariant"] if v["sku"] == "212-66010")
    assert v["gtin"] == "7290110939311"
    assert "joined by identical SKU" in tr.sources["hasVariant[212-66010].gtin"]["note"]
    assert v["offers"]["price"] == 39 and v["offers"]["priceCurrency"] == "GBP"
    assert v["offers"]["availability"] == "https://schema.org/InStock"
    assert g["aggregateRating"] == {"@type": "AggregateRating", "ratingValue": 4.3, "reviewCount": 1236684, "bestRating": 5}
    ret = next(n for n in doc["@graph"] if n["@type"] == "MerchantReturnPolicy")
    assert (ret["applicableCountry"], ret["merchantReturnDays"], ret["returnFees"]) == ("GB", 60, "https://schema.org/FreeReturn")
    ship = next(n for n in doc["@graph"] if n["@type"] == "OfferShippingDetails")
    assert ship["shippingRate"] == {"@type": "MonetaryAmount", "value": 3.95, "currency": "GBP"}
    assert ship["deliveryTime"]["transitTime"]["minValue"] == 1


def test_every_emitted_fact_has_a_source():
    doc, tr = build("wult-classic-uk", "UK", "GB")
    g = group(doc)
    for path in ("ProductGroup.name", "ProductGroup.description", "ProductGroup.image", "ProductGroup.brand.name",
                 "ProductGroup.productGroupID", "ProductGroup.aggregateRating", "MerchantReturnPolicy.merchantReturnDays",
                 "OfferShippingDetails.shippingRate", "hasVariant[212-66005].sku", "hasVariant[212-66005].offers.price",
                 "hasVariant[212-66005].offers.availability", "hasVariant[212-66005].url"):
        assert path in tr.sources, path
        assert tr.sources[path]["url"].startswith("https://www.ilmakiage.com/")
    assert len(g["hasVariant"]) == 50


def test_missing_facts_become_todo_not_values():
    doc, tr = build("after-party-us", "US", "US")
    g = group(doc)
    assert all("gtin" not in v and "url" not in v for v in g["hasVariant"])
    fields = {t.field for t in tr.todos}
    assert {"hasVariant[*].gtin", "hasVariant[*].url", "additionalProperty Skin type"} <= fields
    assert not any(p["name"] == "Skin type" for p in g["additionalProperty"])


def test_de_shipping_left_out_because_copy_is_contradictory():
    doc, tr = build("wult-classic-de", "DE", "DE")
    assert not any(n["@type"] == "OfferShippingDetails" for n in doc["@graph"])
    assert "shippingDetails" not in group(doc)["hasVariant"][0]["offers"]
    assert any(t.field == "OfferShippingDetails" and "Österreich" in t.reason for t in tr.todos)
    assert group(doc)["additionalProperty"][2] == {"@type": "PropertyValue", "name": "Skin type", "value": "alle"}


def test_dead_page_generates_nothing():
    doc, tr = build("wult-glow-uk", "UK", "GB")
    assert doc is None and tr.todos[0].field == "(page)"


def test_existing_markup_price_is_not_copied_when_page_differs():
    p = page("wult-classic-us").model_copy(deep=True)
    p.shades[0].markup_price.value = 99  # pretend the old markup is stale
    doc, _ = gen.build(p, policy("US"), "US", all_pages(), "https://www.ilmakiage.com/faq")
    assert group(doc)["hasVariant"][0]["offers"]["price"] == 45


# --- validator -------------------------------------------------------------------------------------

def test_vocabulary_errors():
    bad = {"@context": "https://schema.org", "@type": "Product", "name": "x", "colour": "red", "image": "i",
           "offers": {"@type": "Offer", "price": 1, "priceCurrency": "USD", "availability": "https://schema.org/NewCondition",
                      "merchantReturnDays": 3}}
    msgs = [i.message for i in check_vocabulary(bad)]
    assert any("colour is not a schema.org property" in m for m in msgs)
    assert any("NewCondition is a OfferItemCondition" in m for m in msgs)
    assert any("merchantReturnDays is not a property of Offer" in m for m in msgs)
    assert check_vocabulary({"@type": "Prodcut"})[0].message == "@type Prodcut is not a schema.org class"


def test_subclass_domains_are_allowed():
    # ProductGroup inherits Product's properties; color is declared on Product
    assert check_vocabulary({"@type": "ProductGroup", "name": "x", "color": "red"}) == []


def test_google_required_fields():
    doc = {"@type": "ProductGroup", "hasVariant": [{"@type": "Product", "name": "v", "image": "i",
                                                    "offers": {"@type": "Offer", "price": 1}}],
           "x": {"@type": "MerchantReturnPolicy", "returnPolicyCategory": "https://schema.org/MerchantReturnFiniteReturnWindow"}}
    msgs = [i.message for i in check_google(doc) if i.level == "error"]
    assert "ProductGroup needs name (product-variants)" in msgs
    assert "each variant needs a unique id: sku or gtin" in msgs
    assert "Offer needs priceCurrency" in msgs
    assert "merchantReturnDays is required for a finite return window" in msgs


# --- feed ------------------------------------------------------------------------------------------

def test_feed_rows_classic_us():
    rows = feed.rows_for(page("wult-classic-us"), gen._gtin_index(all_pages()))
    assert len(rows) == 50
    r = next(r for r in rows if r.values["id"] == "212-66010")
    assert r.values["item_group_id"] == "IM212-600000"
    assert r.values["price"] == "45.00 USD"
    assert r.values["availability"] == "in_stock"
    assert r.values["variant_option"] == "Shade:10"
    assert r.values["gtin"] == "7290110939311"
    assert 'Product details:Finish:"Natural-matte"' in r.values["product_detail"]
    assert 'Product details:Undertone:"pink"' in r.values["product_detail"]
    assert "Skin type" not in r.values["product_detail"]
    assert r.values["question_and_answer"].startswith('"I\'m not sure which shade I am')
    assert r.values["question_and_answer"].count('":"') == 13
    assert "color" in r.todo and "color" not in r.values


def test_feed_upload_has_no_todo_text_review_does():
    rows = feed.rows_for(page("wult-classic-de"), gen._gtin_index(all_pages()))
    up, rev = feed.upload_tsv(rows), feed.review_tsv(rows)
    assert "TODO" not in up
    assert "TODO(the product page has no FAQ)" in rev
    assert up.splitlines()[0].split("\t") == feed.UPLOAD_COLUMNS
    assert all(len(l.split("\t")) == len(feed.UPLOAD_COLUMNS) for l in up.splitlines())
    src = feed.sources_tsv(rows)
    assert "joined by SKU" in src


def test_qa_limits_skip_instead_of_cutting():
    long_a = "x" * 1001
    value, skipped = feed.qa_value([("Q1?", "A1"), ("Q2?", long_a), ("Say \"hi\"?", "ok")])
    assert value == '"Q1?":"A1", "Say \\"hi\\"?":"ok"'
    assert len(skipped) == 1 and "over 1000" in skipped[0]
    many = [(f"Q{i}?", "A") for i in range(35)]
    value, skipped = feed.qa_value(many)
    assert value.count('":"') == 30 and len(skipped) == 5


def test_variant_option_escaping():
    assert feed.esc_option("10, warm: a\\b") == "10\\, warm\\: a\\\\b"


def test_dead_page_has_no_rows():
    assert feed.rows_for(page("wult-glow-uk"), {}) == []


def test_jsonld_round_trips_as_json():
    doc, _ = build("wult-classic-us", "US", "US")
    assert json.loads(json.dumps(doc)) == doc
