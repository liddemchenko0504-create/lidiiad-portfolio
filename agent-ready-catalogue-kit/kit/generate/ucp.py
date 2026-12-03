"""UCP (agentic checkout through Google) readiness checklist.

Based on developers.google.com/merchant/ucp/guides/overview/merchant-center (read 3 Dec 2026).
Every status is either backed by a quoted page fact or says plainly that the pages can't tell.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from kit.models import Policy, ProductPage

UCP_DOC = "https://developers.google.com/merchant/ucp/guides/overview/merchant-center"

RESTRICTIONS = ["Subscriptions", "Installments", "Personalized goods", "Non-new / final sale", "Pre-order",
                "Bundled services", "Special shipping", "Gifting", "In-store activation", "Age restricted",
                "Prohibited content", "Services", "Rentals", "Virtual items", "Software dependencies"]


@dataclass
class Check:
    item: str
    status: str  # "ok" | "not eligible" | "todo" | "confirm with Google" | "not seen"
    detail: str
    evidence: list[str] = field(default_factory=list)


@dataclass
class Checklist:
    sections: list[tuple[str, list[Check]]] = field(default_factory=list)


def build(pages: list[ProductPage], policies: dict[str, Policy], markets: dict[str, dict]) -> Checklist:
    cl = Checklist()
    live = [p for p in pages if p.ok]

    cl.sections.append(("1. Account prerequisites", [
        Check("Merchant Center account in good standing", "todo", "Not visible from public pages; check in Merchant Center."),
        Check("Products approved for free listings", "todo", "Not visible from public pages; check Products > Diagnostics."),
    ]))

    settings = []
    contact = None
    for p in live:
        for n in p.existing.nodes:
            cp = n.get("contactPoint") if isinstance(n, dict) else None
            if isinstance(cp, dict) and cp.get("url"):
                contact = (cp["url"], p.url)
                break
        if contact:
            break
    for m, pol in policies.items():
        faq = markets[m]["faq"]
        if pol.return_days:
            fee = "free (prepaid label)" if pol.free_returns and pol.free_returns.value else "cost not stated"
            settings.append(Check(f"{m}: return policy in Merchant Center", "ok",
                                  f"{pol.return_days.value}-day window, {fee}, link {faq}. Enter these in Merchant Center "
                                  "(the JSON-LD has the same values).",
                                  [f"{pol.return_days.source.method}: {pol.return_days.source.evidence}"]))
        else:
            settings.append(Check(f"{m}: return policy in Merchant Center", "todo",
                                  f"Return window not found on {faq}."))
        settings.append(Check(f"{m}: return_policy_label per product", "todo",
                              "Only needed if some products have a different policy. No product-specific policy was seen."))
    if contact:
        settings.append(Check("Customer support contact", "ok",
                              f"Contact page {contact[0]} (Organization.contactPoint on {contact[1]}). Add it in Merchant Center.",
                              [f"jsonld:Organization.contactPoint.url on {contact[1]}"]))
    else:
        settings.append(Check("Customer support contact", "todo", "No contact point found in the pages' markup."))
    cl.sections.append(("2. Merchant Center settings", settings))

    elig = []
    sub_ev = [f"{p.market} {p.label}: {p.subscription_on_page.source.evidence}" for p in live if p.subscription_on_page]
    sub_ev += [f"{m} FAQ {pol.auto_replenishment.source.method}: {pol.auto_replenishment.value}"
               for m, pol in policies.items() if pol.auto_replenishment]
    sub_ev += [f"{m} FAQ: {pol.prepaid_plan.value}" for m, pol in policies.items() if pol.prepaid_plan]
    elig.append(Check("Subscriptions (recurring billing)", "not eligible" if sub_ev else "not seen",
                      "Auto-Replenishment (\"Abo\" in DE) and the Prepaid Annual Plan are subscriptions: they must not be "
                      "offered through agentic checkout. The one-time purchase of each shade can be; set "
                      "checkout eligibility on the one-time items only." if sub_ev else
                      "No subscription wording found.", sub_ev))
    for r in RESTRICTIONS[1:]:
        key = {"Non-new / final sale": "Final sale"}.get(r, r)
        hits = [f"{p.market} {p.label}: {p.restriction_hits[key].source.evidence}" for p in live if key in p.restriction_hits]
        if r == "Non-new / final sale":
            us = policies.get("US")
            if us and us.international_returns:
                hits.append(f"US FAQ {us.international_returns.source.method}: {us.international_returns.value}")
        if hits:
            elig.append(Check(r, "check", "Wording seen on the pages; decide whether it makes an item ineligible.", hits))
        else:
            elig.append(Check(r, "not seen", "Nothing on the product pages suggests this restriction applies."))
    oos = [(p, [s for s in p.shades if s.in_stock is not None and not s.in_stock.value]) for p in live]
    for p, shades in oos:
        if shades:
            elig.append(Check(f"{p.market} {p.label}: out-of-stock shades", "todo",
                              "Out-of-stock shades can't be bought; keep checkout eligibility off until restocked.",
                              [f"{s.name.value} ({s.sku.value if s.sku else '?'}): {s.in_stock.source.method}" for s in shades]))
    cl.sections.append(("3. Product eligibility", elig))

    tbyb = []
    for m, pol in policies.items():
        ev = []
        if pol.trial_days:
            ev.append(f"{pol.trial_days.source.method}: {pol.trial_days.source.evidence}")
        if pol.trial_charge:
            ev.append(f"{pol.trial_charge.source.method}: {pol.trial_charge.source.evidence}")
        if pol.trial_countries:
            ev.append(f"{pol.trial_countries.source.method}: {pol.trial_countries.value}")
        for p in live:
            if p.market == m and p.shades:
                n = sum(1 for s in p.shades if s.try_at_home and s.try_at_home.value)
                ev.append(f"{p.label}: {n} of {len(p.shades)} shades flagged data-tryathome=1")
        if ev:
            tbyb.append(Check(f"{m}: Try Before You Buy", "confirm with Google",
                              "Google's UCP page doesn't mention trials or deferred payment. TBYB charges at the end of a "
                              f"{pol.trial_days.value if pol.trial_days else '?'}-day trial after a pre-authorisation, so confirm "
                              "with Google whether a TBYB order can be placed through agentic checkout, or keep agentic "
                              "checkout to regular (pay now) orders.", ev))
    us = policies.get("US")
    if us and us.trial_countries:
        for m in ("UK", "DE"):
            pol = policies.get(m)
            if pol and pol.trial_days:
                tbyb.append(Check(f"{m}: is TBYB offered here?", "todo",
                                  f"The US FAQ says \"{us.trial_countries.value}\", but the {m} FAQ describes a "
                                  f"{pol.trial_days.value}-day trial and the {m} pages flag shades as try-at-home. Confirm which is current.",
                                  [us.trial_countries.source.method, pol.trial_days.source.method]))
    cl.sections.append(("4. Try Before You Buy", tbyb))

    sig = [
        Check("native_commerce (checkout_eligibility)", "todo",
              "Defaults to FALSE. Merchant decision per item; the whole group is overwritten on each upload, so send it "
              "complete. Not set in the generated feed."),
        Check("variant_option", "ok",
              f"Generated for {sum(len([s for s in p.shades if s.sku]) for p in live)} shade rows (Shade:<label>); "
              "Google strongly recommends it for UCP."),
        Check("consumer_notice", "not seen", "No legal disclaimer, safety warning or Prop 65 notice on the product pages."),
        Check("merchant_item_id", "todo", "Only needed if your checkout id differs from the feed id; not visible from pages."),
    ]
    cl.sections.append(("5. Feed signals", sig))
    return cl


ICON = {"ok": "[x]", "not eligible": "[!]", "todo": "[ ]", "confirm with Google": "[?]", "not seen": "[-]", "check": "[?]"}


def markdown(cl: Checklist, generated_at: str) -> str:
    out = ["# UCP readiness checklist: IL MAKIAGE foundations (US, UK, DE)", "",
           f"Generated {generated_at} from public pages. Requirements: {UCP_DOC}", "",
           "Legend: [x] done/available · [ ] to do · [!] not eligible · [?] confirm · [-] not seen on the pages", ""]
    for title, checks in cl.sections:
        out += [f"## {title}", ""]
        for c in checks:
            out.append(f"- {ICON.get(c.status, '[ ]')} **{c.item}** ({c.status}): {c.detail}")
            for e in c.evidence:
                out.append(f"  - {e}")
        out.append("")
    return "\n".join(out)
