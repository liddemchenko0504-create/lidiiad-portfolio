from decimal import Decimal

import pytest
from conftest import policy

from kit.extract import jsonld, policy as policy_x
from kit.models import Source


def ld(*blocks: str) -> str:
    return "<html><head>" + "".join(f'<script type="application/ld+json">{b}</script>' for b in blocks) + "</head><body></body></html>"


# --- JSON-LD ---------------------------------------------------------------------------------------

def test_graph_is_flattened_and_indexed():
    html = ld('{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"X"},'
              '{"@type":"ProductGroup","name":"G","productGroupID":"G1","hasVariant":[{"@type":"Product","sku":"A",'
              '"offers":{"@type":"Offer","price":1}}],"aggregateRating":{"@type":"AggregateRating","ratingValue":4}},'
              '{"@type":"BreadcrumbList","itemListElement":[{"@type":"ListItem","position":2,"item":{"@id":"u2","name":"Two"}},'
              '{"@type":"ListItem","position":1,"name":"One"}]},'
              '{"@type":"FAQPage","mainEntity":[{"@type":"Question","name":"Q?","acceptedAnswer":{"@type":"Answer","text":"<b>A</b>"}}]}]}')
    m = jsonld.parse(html, "https://example.test")
    assert m.types == ["Organization", "ProductGroup", "BreadcrumbList", "FAQPage"]
    assert m.product_group["name"] == "G" and set(m.variants) == {"A"}
    assert m.breadcrumb == ["One", "Two"]
    assert m.faq[0].question == "Q?" and m.faq[0].answer == "A"
    assert m.aggregate_rating["ratingValue"] == 4
    assert jsonld.has(m, "ProductGroup.hasVariant.offers.price")
    assert not jsonld.has(m, "ProductGroup.offers")


def test_no_or_broken_jsonld():
    assert jsonld.parse("<html><body>hi</body></html>", "u").types == []
    m = jsonld.parse(ld('{"@type": "Product", "name": '), "u")  # malformed block is skipped
    assert m.product is None


def test_single_product_and_list_type():
    m = jsonld.parse(ld('{"@context":"https://schema.org","@type":["Product","Thing"],"name":"P"}'), "u")
    assert m.product["name"] == "P" and "Thing" in m.types


def test_pretty_wraps_several_nodes():
    assert jsonld.pretty([]) .startswith("// no JSON-LD")
    assert '"@graph"' in jsonld.pretty([{"@type": "A"}, {"@type": "B"}])


def test_source_needs_url_and_method():
    with pytest.raises(ValueError):
        Source(url="", method="dom:x")
    with pytest.raises(ValueError):
        Source(url="u", method=" ")


# --- /faq policies ---------------------------------------------------------------------------------

def test_us_policy():
    p = policy("US")
    assert p.return_days.value == 90  # regular orders, not the 14-day trial window in the same answer
    assert "purchase date" in p.return_days.source.evidence
    assert p.free_returns.value and p.return_by_mail.value
    assert p.in_store_returns.value is False
    assert p.trial_days.value == 14  # not the occasional "extended 30-day trial"
    assert p.trial_countries.value == "Try Before You Buy is only available in the US and Canada"
    assert p.auto_replenishment is not None and p.prepaid_plan is not None
    assert (p.ship_free_over.value, p.ship_rate.value, p.ship_transit.value) == (Decimal("50"), Decimal("5.00"), (2, 10))
    assert p.international_returns.value.startswith("If you place an order on our US/CA site")


def test_uk_policy():
    p = policy("UK")
    assert p.return_days.value == 60
    assert p.trial_days.value == 14
    assert p.trial_countries is None
    assert (p.ship_free_over.value, p.ship_rate.value, p.ship_transit.value) == (Decimal("50"), Decimal("3.95"), (1, 4))


def test_de_policy_and_copy_problem():
    p = policy("DE")
    assert p.return_days.value == 60
    assert "Kaufdatum" in p.return_days.source.evidence
    assert p.trial_days.value == 14
    assert p.auto_replenishment.value.startswith("Abo-Option")
    assert (p.ship_free_over.value, p.ship_rate.value) == (Decimal("60"), Decimal("4.95"))
    assert p.shipping[0].question == "WELCHE VERSANDOPTIONEN BIETET IHR IN DEUTSCHLAND AN?"
    assert len(p.ship_notes) == 1 and "Österreich" in p.ship_notes[0]


def test_unknown_wording_gives_nothing():
    html = ("<html><body><div class='faq-container'><div class='question'>Returns?</div>"
            "<div class='answer'>Ask us about returns.</div></div></body></html>")
    p = policy_x.extract(html, market="US", url="u", status=200)
    assert p.return_days is None and p.ship_rate is None and p.free_returns is None
    assert len(p.relevant_qas) == 1


def test_faq_error_page():
    p = policy_x.extract("<html><head><title>Error Page</title></head><body></body></html>", market="UK", url="u", status=404)
    assert p.return_days is None and p.relevant_qas == []
