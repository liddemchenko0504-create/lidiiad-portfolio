"""Return, trial (Try Before You Buy), subscription and shipping facts from a market's /faq page.

Each fact keeps the question it was read from. The patterns are written for the wording on the
US, UK (English) and DE (German) FAQ pages as of 3 Dec 2026; if the wording changes, the fact
becomes missing (and is reported as TODO), never guessed.
"""
from __future__ import annotations

import re
from decimal import Decimal

from lxml import html as lxml_html

from kit.extract.page import clean, is_error_page
from kit.models import QA, Policy, S, Source

RELEVANT_Q = re.compile(
    r"return|exchange|refund|try before you buy|trial|ship|deliver|auto[- ]?replenish|prepaid annual plan|"
    r"rückgabe|umtausch|versand|liefer|teste bevor|\babo\b", re.I)

RETURN_DAYS = [
    re.compile(r"non-Try Before you Buy order[^.]*?within (\d+) days of (?:your|the) purchase date", re.I),
    re.compile(r"within (\d+) days of (?:your|the) purchase date", re.I),
    re.compile(r"innerhalb von (\d+) Tagen nach dem Kaufdatum", re.I),
]
PREPAID_LABEL = re.compile(r"(download (?:a|your) (?:free |prepaid )*(?:prepaid )?return label|vorausbezahltes Rückgabeetikett[^.]*herunterladen)", re.I)
NO_IN_STORE = re.compile(r"do not offer returns or exchanges.{0,120}?in person", re.I)
INTERNATIONAL = re.compile(r"((?<=\. )[^.]*international[^.]*not eligible to return[^.]*\.|[^.]*keine Rücksendungen von international[^.]*\.)", re.I)
TRIAL_DAYS = [  # the standard trial, not the occasional "extended 30-day trial"
    re.compile(r"(?<!extended )\b(\d+)-day (?:\(from date of delivery\) )?trial", re.I),
    re.compile(r"Teste bevor du zahlst-Bestellungen musst du [^.]*?innerhalb von (\d+) Tagen", re.I),
]
TRIAL_CHARGE = re.compile(r"(preauthorization for the full amount of the order)", re.I)
TRIAL_COUNTRIES = re.compile(r"(Try Before You Buy is only available in [^.]+)\.", re.I)
SUBSCRIPTION = re.compile(r"(Auto-Replenishment option will automatically send[^.]*\.|Abo-Option sendet dir automatisch[^.]*\.)", re.I)
PREPAID_PLAN = re.compile(r"prepaid annual plan", re.I)

SHIPPING_Q = re.compile(r"shipping options|versandoptionen", re.I)
FREE_OVER = [
    re.compile(r"FREE on orders of ([$£€])\s?(\d+(?:[.,]\d+)?)", re.I),
    re.compile(r"orders above ([$£€])(\d+(?:[.,]\d+)?), shipping is FREE", re.I),
    re.compile(r"KOSTENLOSEN Versand für alle Bestellungen über (\d+(?:,\d+)?) ?(€)", re.I),
]
RATE = [
    re.compile(r"All other BUY orders ship for ([$£€])(\d+(?:\.\d+)?)", re.I),
    re.compile(r"orders below [$£€]\d+, the shipping fee is ([$£€])(\d+(?:\.\d+)?)", re.I),
    re.compile(r"Versandpauschale von (\d+(?:,\d+)?) ?(€)", re.I),
]
TRANSIT = re.compile(r"(?:delivered within|innerhalb von) (\d+)\s?[–-]\s?(\d+) (business days|working days|Werktagen)", re.I)
MARKET_COUNTRY_WORD = {"DE": ("Deutschland", "Österreich")}


def _amount(groups: tuple[str, ...]) -> Decimal:
    num = next(g for g in groups if g and re.search(r"\d", g))
    return Decimal(num.replace(",", "."))


def _first(qas: list[QA], patterns, q_filter=None):
    for pat in patterns if isinstance(patterns, list) else [patterns]:
        for qa in qas:
            if q_filter and not q_filter.search(qa.question):
                continue
            if m := pat.search(qa.answer):
                return qa, m
    return None, None


def faq_entries(html: str, url: str) -> list[QA]:
    doc = lxml_html.fromstring(html)
    out = []
    for i, q in enumerate(doc.xpath("//div[contains(@class,'faq-container')]//div[contains(concat(' ',normalize-space(@class),' '),' question ')]")):
        a = q.getnext()
        qt, at = clean(q.text_content()), clean(a.text_content()) if a is not None else ""
        if qt and at:
            out.append(QA(question=qt, answer=at, source=Source(url=url, method=f"dom:.faq-container .question[{i}]", evidence=qt)))
    return out


def extract(html: str, *, market: str, url: str, status: int | None, error: str | None = None) -> Policy:
    pol = Policy(market=market, url=url, status=status)
    if error or not html:
        return pol
    doc = lxml_html.fromstring(html)
    if is_error_page(doc):
        return pol
    qas = faq_entries(html, url)
    pol.relevant_qas = [qa for qa in qas if RELEVANT_Q.search(qa.question)]

    def fact(value, qa: QA, m: re.Match):
        return S(value, url, f"faq:\"{qa.question}\"", "…" + m.group(0)[:300] + "…")

    qa, m = _first(qas, RETURN_DAYS, re.compile(r"return|rückgabe", re.I))
    if qa:
        pol.return_days = fact(int(m.group(1)), qa, m)
    qa, m = _first(qas, PREPAID_LABEL)
    if qa:
        pol.free_returns = fact(True, qa, m)
        pol.return_label = fact("download and print", qa, m)
        pol.return_by_mail = fact(True, qa, m)
    qa, m = _first(qas, NO_IN_STORE)
    if qa:
        pol.in_store_returns = fact(False, qa, m)
    qa, m = _first(qas, INTERNATIONAL)
    if qa:
        pol.international_returns = fact(clean(m.group(1)), qa, m)
    qa, m = _first(qas, TRIAL_DAYS)
    if qa:
        pol.trial_days = fact(int(m.group(1)), qa, m)
    qa, m = _first(qas, TRIAL_CHARGE)
    if qa:
        pol.trial_charge = fact("Pre-authorisation for the full order amount; charged at the end of the trial", qa, m)
    qa, m = _first(qas, TRIAL_COUNTRIES)
    if qa:
        pol.trial_countries = fact(m.group(1), qa, m)
    qa, m = _first(qas, SUBSCRIPTION)
    if qa:
        pol.auto_replenishment = fact(clean(m.group(1)), qa, m)
    for qa in qas:
        if PREPAID_PLAN.search(qa.question):
            pol.prepaid_plan = S(qa.question, url, f"faq:\"{qa.question}\"")
            break

    ship_qas = [qa for qa in qas if SHIPPING_Q.search(qa.question)]
    words = MARKET_COUNTRY_WORD.get(market)
    if words:  # DE has one question per country: use Germany's
        own = [qa for qa in ship_qas if words[0].lower() in qa.question.lower()]
        ship_qas = own or ship_qas
    pol.shipping = ship_qas
    qa, m = _first(ship_qas, FREE_OVER)
    if qa:
        pol.ship_free_over = fact(_amount(m.groups()), qa, m)
    qa, m = _first(ship_qas, RATE)
    if qa:
        pol.ship_rate = fact(_amount(m.groups()), qa, m)
    qa, m = _first(ship_qas, TRANSIT)
    if qa:
        pol.ship_transit = fact((int(m.group(1)), int(m.group(2))), qa, m)
    if words:
        for qa in ship_qas:
            if words[0].lower() in qa.question.lower() and words[1].lower() in qa.answer.lower():
                pol.ship_notes.append(f"The answer to \"{qa.question}\" gives the delivery time for "
                                      f"{words[1]}, not {words[0]}: check the copy before using it.")
    return pol
