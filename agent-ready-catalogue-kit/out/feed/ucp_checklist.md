# UCP readiness checklist: IL MAKIAGE foundations (US, UK, DE)

Generated 2026-12-03T20:59:18Z from public pages. Requirements: https://developers.google.com/merchant/ucp/guides/overview/merchant-center

Legend: [x] done/available · [ ] to do · [!] not eligible · [?] confirm · [-] not seen on the pages

## 1. Account prerequisites

- [ ] **Merchant Center account in good standing** (todo): Not visible from public pages; check in Merchant Center.
- [ ] **Products approved for free listings** (todo): Not visible from public pages; check Products > Diagnostics.

## 2. Merchant Center settings

- [x] **US: return policy in Merchant Center** (ok): 90-day window, free (prepaid label), link https://www.ilmakiage.com/faq. Enter these in Merchant Center (the JSON-LD has the same values).
  - faq:"What is your return and exchange policy?": …non-Try Before you Buy order in the US or Canada, you must initiate the return or exchange within 90 days of your purchase date…
- [ ] **US: return_policy_label per product** (todo): Only needed if some products have a different policy. No product-specific policy was seen.
- [x] **UK: return policy in Merchant Center** (ok): 60-day window, free (prepaid label), link https://www.ilmakiage.com/uk/faq. Enter these in Merchant Center (the JSON-LD has the same values).
  - faq:"What is your return and exchange policy?": …within 60 days of your purchase date…
- [ ] **UK: return_policy_label per product** (todo): Only needed if some products have a different policy. No product-specific policy was seen.
- [x] **DE: return policy in Merchant Center** (ok): 60-day window, free (prepaid label), link https://www.ilmakiage.com/de/faq. Enter these in Merchant Center (the JSON-LD has the same values).
  - faq:"WIE LAUTEN EURE RÜCKGABE- UND UMTAUSCHBEDINGUNGEN?": …innerhalb von 60 Tagen nach dem Kaufdatum…
- [ ] **DE: return_policy_label per product** (todo): Only needed if some products have a different policy. No product-specific policy was seen.
- [x] **Customer support contact** (ok): Contact page https://www.ilmakiage.com/contact-us (Organization.contactPoint on https://www.ilmakiage.com/im212-600000-woke-up-like-this). Add it in Merchant Center.
  - jsonld:Organization.contactPoint.url on https://www.ilmakiage.com/im212-600000-woke-up-like-this

## 3. Product eligibility

- [!] **Subscriptions (recurring billing)** (not eligible): Auto-Replenishment ("Abo" in DE) and the Prepaid Annual Plan are subscriptions: they must not be offered through agentic checkout. The one-time purchase of each shade can be; set checkout eligibility on the one-time items only.
  - US Woke Up Like This Classic: …or more (excluding promotions) shipped to addresses within the 50 US states, and free on Auto-Replenishment orders starting from your second order. All other BUY orders ship for $5.00. Try Before Y…
  - DE Woke Up Like This Classic: …total begeistert. Die Foundation04/03/2612345 DEINE PRODUKTE. NACH DEINEM ZEITPLAN Unser Abo Service liefert automatisch die Produkte die du brauchst, wann du sie brauchst. Wir werden nur di…
  - US Woke Up Like This Glow: …or more (excluding promotions) shipped to addresses within the 50 US states, and free on Auto-Replenishment orders starting from your second order. All other BUY orders ship for $5.00. Try Before Y…
  - US FAQ faq:"WHAT IS AUTO-REPLENISHMENT?": Auto-Replenishment option will automatically send you your products based on your chosen frequency (2, 3, or 4 months).
  - UK FAQ faq:"WHAT IS AUTO-REPLENISHMENT?": Auto-Replenishment option will automatically send you your products based on your chosen frequency (2, 3, or 4 months).
  - DE FAQ faq:"WAS IST EIN ABO UND WORIN BESTEHT ES?": Abo-Option sendet dir automatisch deine Produkte, in dem von dir gewählten Rhythmus (alle 2, 3 oder 4 Monate).
  - US FAQ: WHAT IS A PREPAID ANNUAL PLAN AND HOW DOES IT WORK?
  - UK FAQ: WHAT IS A PREPAID ANNUAL PLAN AND HOW DOES IT WORK?
- [-] **Installments** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Personalized goods** (not seen): Nothing on the product pages suggests this restriction applies.
- [?] **Non-new / final sale** (check): Wording seen on the pages; decide whether it makes an item ineligible.
  - US FAQ faq:"CAN I MAKE AN INTERNATIONAL RETURN OR EXCHANGE?": If you place an order on our US/CA site to an international country, you are not eligible to return or exchange.
- [-] **Pre-order** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Bundled services** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Special shipping** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Gifting** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **In-store activation** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Age restricted** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Prohibited content** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Services** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Rentals** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Virtual items** (not seen): Nothing on the product pages suggests this restriction applies.
- [-] **Software dependencies** (not seen): Nothing on the product pages suggests this restriction applies.
- [ ] **US Woke Up Like This Classic: out-of-stock shades** (todo): Out-of-stock shades can't be bought; keep checkout eligibility off until restocked.
  - 200 (212-66200): dom:div.amconf-image-container[data-id=750]@data-qty
- [ ] **US After Party: out-of-stock shades** (todo): Out-of-stock shades can't be bought; keep checkout eligibility off until restocked.
  - 30 (212-88030): dom:div.amconf-image-container[data-id=925]@data-qty
  - 105 (212-88105): dom:div.amconf-image-container[data-id=941]@data-qty
  - 120 (212-88120): dom:div.amconf-image-container[data-id=939]@data-qty
  - 185 (212-88185): dom:div.amconf-image-container[data-id=947]@data-qty
  - 205 (212-88205): dom:div.amconf-image-container[data-id=951]@data-qty
  - 210 (212-88210): dom:div.amconf-image-container[data-id=952]@data-qty
  - 245 (212-88245): dom:div.amconf-image-container[data-id=958]@data-qty
  - 250 (212-88250): dom:div.amconf-image-container[data-id=959]@data-qty

## 4. Try Before You Buy

- [?] **US: Try Before You Buy** (confirm with Google): Google's UCP page doesn't mention trials or deferred payment. TBYB charges at the end of a 14-day trial after a pre-authorisation, so confirm with Google whether a TBYB order can be placed through agentic checkout, or keep agentic checkout to regular (pay now) orders.
  - faq:"WHAT IS YOUR POLICY FOR TRY BEFORE YOU BUY RETURNS AND EXCHANGES?": …14-day (from date of delivery) trial…
  - faq:"HOW DOES IT WORK?": …preauthorization for the full amount of the order…
  - faq:"WHAT COUNTRIES CAN PARTICIPATE IN TRY BEFORE YOU BUY?": Try Before You Buy is only available in the US and Canada
  - Woke Up Like This Classic: 50 of 50 shades flagged data-tryathome=1
  - Woke Up Like This Glow: 50 of 50 shades flagged data-tryathome=1
  - After Party: 0 of 49 shades flagged data-tryathome=1
- [?] **UK: Try Before You Buy** (confirm with Google): Google's UCP page doesn't mention trials or deferred payment. TBYB charges at the end of a 14-day trial after a pre-authorisation, so confirm with Google whether a TBYB order can be placed through agentic checkout, or keep agentic checkout to regular (pay now) orders.
  - faq:"HOW DOES IT WORK?": …14-day trial…
  - faq:"HOW DOES IT WORK?": …preauthorization for the full amount of the order…
  - Woke Up Like This Classic: 50 of 50 shades flagged data-tryathome=1
- [?] **DE: Try Before You Buy** (confirm with Google): Google's UCP page doesn't mention trials or deferred payment. TBYB charges at the end of a 14-day trial after a pre-authorisation, so confirm with Google whether a TBYB order can be placed through agentic checkout, or keep agentic checkout to regular (pay now) orders.
  - faq:"WIE LAUTEN EURE RÜCKGABE- UND UMTAUSCHBEDINGUNGEN?": …Teste bevor du zahlst-Bestellungen musst du den Vorgang innerhalb von 14 Tagen…
  - Woke Up Like This Classic: 50 of 50 shades flagged data-tryathome=1
- [ ] **UK: is TBYB offered here?** (todo): The US FAQ says "Try Before You Buy is only available in the US and Canada", but the UK FAQ describes a 14-day trial and the UK pages flag shades as try-at-home. Confirm which is current.
  - faq:"WHAT COUNTRIES CAN PARTICIPATE IN TRY BEFORE YOU BUY?"
  - faq:"HOW DOES IT WORK?"
- [ ] **DE: is TBYB offered here?** (todo): The US FAQ says "Try Before You Buy is only available in the US and Canada", but the DE FAQ describes a 14-day trial and the DE pages flag shades as try-at-home. Confirm which is current.
  - faq:"WHAT COUNTRIES CAN PARTICIPATE IN TRY BEFORE YOU BUY?"
  - faq:"WIE LAUTEN EURE RÜCKGABE- UND UMTAUSCHBEDINGUNGEN?"

## 5. Feed signals

- [ ] **native_commerce (checkout_eligibility)** (todo): Defaults to FALSE. Merchant decision per item; the whole group is overwritten on each upload, so send it complete. Not set in the generated feed.
- [x] **variant_option** (ok): Generated for 249 shade rows (Shade:<label>); Google strongly recommends it for UCP.
- [-] **consumer_notice** (not seen): No legal disclaimer, safety warning or Prop 65 notice on the product pages.
- [ ] **merchant_item_id** (todo): Only needed if your checkout id differs from the feed id; not visible from pages.
