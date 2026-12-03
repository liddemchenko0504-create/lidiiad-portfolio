from decimal import Decimal

import pytest
from conftest import page

from kit.extract import page as page_x


def mk(body: str, head: str = "", title: str = "Test | IL MAKIAGE") -> str:
    return f"<!DOCTYPE html><html lang='en'><head><title>{title}</title>{head}</head><body>{body}</body></html>"


def x(html: str, market="US", status=200):
    return page_x.extract(html, product="p", label="P", market=market, url="https://example.test/p",
                          url_source="test", status=status)


# --- Classic US: the richest page --------------------------------------------------------------

def test_classic_us_identity_and_price(classic_us):
    p = classic_us
    assert p.ok and p.error is None
    assert p.name.value.startswith("WOKE UP LIKE THIS")
    assert "encore" not in p.name.value.lower()  # the second, hidden H1 is skipped
    assert p.markup_name.value == "Woke Up Like This Classic Foundation (Series CL)"
    assert p.item_group_id.value == "IM212-600000"
    assert (p.price.value, p.currency.value) == (Decimal("45"), "USD")
    assert p.price.source.evidence == "$45"
    assert p.brand.value == "IL MAKIAGE"
    assert p.description.value.startswith("Woke Up Like This is a powerful")


def test_classic_us_shades_join_picker_sku_stock_and_markup(classic_us):
    shades = classic_us.shades
    assert len(shades) == 50
    s10 = next(s for s in shades if s.name.value == "10")
    assert s10.sku.value == "212-66010"
    assert s10.undertone.value == "pink" and s10.tone_group.value == "Light"
    assert s10.gtin.value == "7290110939311"
    assert s10.gtin.source.method == "jsonld:ProductGroup.hasVariant[sku=212-66010].gtin"
    assert s10.url.value == "https://www.ilmakiage.com/212-66010-woke-up-like-this"
    assert s10.markup_color.value == "Shade 10"
    assert s10.try_at_home.value is True
    assert sum(1 for s in shades if s.gtin) == 50
    assert sum(1 for s in shades if s.in_stock.value) == 49
    assert classic_us.availability.value == "InStock"
    assert classic_us.availability.source.evidence == "49 of 50 shades in stock"


def test_classic_us_markup_stock_matches_page(classic_us):
    for s in classic_us.shades:
        assert (s.markup_availability.value == "InStock") == s.in_stock.value


def test_classic_us_attributes(classic_us):
    p = classic_us
    assert p.finish.value == "Natural-matte"
    assert p.finish.source.method.startswith("dom:div.tab_left")
    assert p.coverage.value.lower() == "buildable medium-to-high"
    assert p.skin_types == []  # "all skin tones" is about shade range, not skin type
    assert any(m.source.method.startswith("jsonld:") for m in p.mentions["coverage"])
    assert p.size.value == "30 mL / 1 fl oz"


def test_classic_us_rating_breadcrumb_faq_markup(classic_us):
    p = classic_us
    assert (p.rating.value, p.rating.count, p.rating.best) == (Decimal("4.3"), 1236684, Decimal("5"))
    assert [b.value for b in p.breadcrumb] == ["Home", "Woke Up Like This Classic Foundation"]
    assert len(p.faq) == 13
    assert p.faq[0].question.startswith("I'm not sure which shade I am")
    assert {"ProductGroup", "BreadcrumbList", "FAQPage", "Organization"} <= set(p.existing.types)
    assert len(p.existing.variants) == 50
    assert p.subscription_on_page.value == "Auto-Replenishment"
    assert p.trial_on_page.value == "Try Before You Buy"


# --- other pages -------------------------------------------------------------------------------

def test_glow_us_finish_stated_two_ways():
    p = page("wult-glow-us")
    finishes = {m.value for m in p.mentions["finish"]}
    assert "Radiant dewy" in finishes and "Radiant glow" in finishes  # bullet vs JSON-LD
    assert p.coverage.value.lower() == "buildable light-to-medium"


def test_after_party_has_no_product_markup_and_no_shade_urls():
    p = page("after-party-us")
    assert p.existing.types == ["Organization"]
    assert p.existing.product_group is None
    assert len(p.shades) == 49
    assert all(s.url is None and s.gtin is None for s in p.shades)
    assert all(s.try_at_home.value is False for s in p.shades)
    assert p.item_group_id.value == "IM212-99000"
    assert [b.value for b in p.breadcrumb] == ["Home", "Face", "Foundation", "AFTER PARTY"]
    assert {m.value.lower() for m in p.mentions["coverage"]} >= {"full", "medium-to-full buildable"}
    assert p.faq == []


def test_classic_uk_price_and_no_gtins():
    p = page("wult-classic-uk")
    assert (p.price.value, p.currency.value) == (Decimal("39"), "GBP")
    assert p.existing.types == ["Organization"]
    assert all(s.gtin is None for s in p.shades)
    assert p.shades[0].url.value.startswith("https://www.ilmakiage.com/uk/")
    assert p.rating.count == 1236684


def test_classic_de_german_copy_and_widget_rating():
    p = page("wult-classic-de")
    assert (p.price.value, p.currency.value) == (Decimal("49"), "EUR")
    assert p.price.source.evidence == "49€"
    assert p.finish.value == "Natürliches, mattes"
    assert "mittlere bis starke" in p.coverage.value
    assert [s.value for s in p.skin_types] == ["alle"]
    assert p.shades[0].tone_group.value == "Hell"
    assert (p.rating.value, p.rating.count) == (Decimal("4.5"), 852134)  # no aria label; read from the widget
    assert p.rating.source.method.startswith("dom:div.yotpo-widget-instance")
    assert p.breadcrumb[0].value == "Startseite"
    assert p.subscription_on_page.value.startswith("Abo")


def test_error_page_is_not_a_product():
    p = page("wult-glow-uk")
    assert not p.ok
    assert p.shades == [] and p.price is None
    assert p.error == "HTTP 404"


# --- hand-built edge cases ---------------------------------------------------------------------

def test_error_page_with_200_status_is_detected():
    p = x(mk("<h1>Oops</h1>", title="Error Page"))
    assert not p.ok and "Error Page" in p.error


@pytest.mark.parametrize("text,value,currency", [("$45", "45", "USD"), ("£39.50", "39.50", "GBP"),
                                                 ("49,00 €", "49.00", "EUR"), ("1,049.00 $", "1049.00", "USD")])
def test_price_formats(text, value, currency):
    p = x(mk(f"<h1>Thing</h1><div class='price-box'><span class='price'>{text}</span></div>"))
    assert p.price.value == Decimal(value) and p.currency.value == currency


def test_unknown_currency_symbol_gives_no_price():
    p = x(mk("<h1>Thing</h1><div class='price-box'><span class='price'>CHF 45</span></div>"))
    assert p.price is None and p.currency is None


def test_shade_without_sku_data_keeps_name_only():
    body = ("<h1>Thing</h1><div class='amconf-color-container' data-shade='9' data-id='1' title='5' "
            "data-family='5|Deep-#000|olive'></div>")
    p = x(mk(body))
    s = p.shades[0]
    assert s.name.value == "5" and s.sku is None and s.in_stock is None
    assert s.undertone.value == "olive" and s.tone_group.value == "Deep"
    assert p.availability is None  # no stock data -> no availability claim


def test_skin_type_wording():
    body = ("<h1>T</h1><div class='tab_left'><ul><li>Natural matte finish</li>"
            "<li>Made for oily and combination skin types</li><li>50 shades for all skin tones</li></ul></div>")
    p = x(mk(body))
    assert [s.value for s in p.skin_types] == ["oily and combination"]
    assert p.finish.value.lower() == "natural matte"


def test_rating_count_without_stars():
    p = x(mk("<h1>T</h1><div class='yotpo-widget-instance'> 120 Reviews </div>"))
    assert p.rating.count == 120 and p.rating.value is None


def test_no_html_and_fetch_error():
    p = x("", status=None)
    assert not p.ok
    p = page_x.extract("", product="p", label="P", market="US", url="u", url_source="t", status=None, error="Timeout")
    assert p.error == "Timeout"
