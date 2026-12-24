# CFO Memo — Zippto Night Delivery & Free-Delivery Offer

**Date:** 24 December 2026  
**Period analysed:** 28 September – 22 November 2026 (8 weeks / 56 nights; 42,000 assigned users; 16 night-enabled stores)  
**Sources:** `reports/answers.md`, `reports/experiment.md`, `reports/scenarios.md` *(all scenario figures below are **estimates**)*

---

## Decision

**Recommendation: End free night delivery and charge the standard ₹25 night delivery fee to all users.**

**Ending free delivery alone will not make night delivery profitable overall.** Over the 8-week test, night delivery lost **₹714,893** (Option B). Even if every user paid the ₹25 fee (estimated from control-group behaviour), nights would still lose an **estimated ₹446,229** across all four cities combined (**−₹722,644** under Option C).

---

## Evidence

1. **Night delivery loses money today (after store cost).** Night contribution margin is **−₹24.36 per order** after fixed night store cost (₹2,300/store/night, ₹2.06M total), compared with **+₹94.88 per order** during the day. Under Option C (100% of refunds deducted), night margin is **−₹34.44 per order** (day **+₹86.76**).
2. **Free delivery destroyed variable margin.** Before fixed store cost, free delivery changed night contribution margin by **−₹12.73 per assigned user** (95% CI: **−₹14.35 to −₹11.14**, *p* < 0.0001; Option C: **−₹13.64**). Waiving ₹25 cost **−₹16.25/user** on baseline orders while extra orders added only **+₹3.30/user** (+₹0.22/user mix). To break even on fees alone, free delivery needed **+73.2%** lift (Option B; **+104.1%** Option C), far above the **+14.85%** observed.
3. **The order lift faded to zero.** Night order lift fell from **+36.57%** in experiment Week 1 (W9, CI: +26.80% to +46.81%) to **−0.03%** in Week 8 (W16, CI: −7.29% to +7.63%, *p* = 0.9951). The downward trend is confirmed across all tests (*p* ≤ 0.0039).

---

## Next Step: Break-Even Check & Proposed Trial *(Recommendation)*

Using control-group behaviour (₹59.13 variable margin/order at ₹25 fee, Option B; ₹49.01 Option C) against the ₹2,300/store/night fixed cost, a store needs **38.9 orders/store-night** (Option B; **46.9** Option C) to break even.

| City | Expected Ord/Store-Night *(est.)* | Break-Even Ord/Store-Night *(est., Opt B)* | Est. 8-Week P&L *(Opt B)* | Est. 8-Week P&L *(Opt C)* |
| --- | ---: | ---: | ---: | ---: |
| **Bengaluru** | **42.6** | 39.1 | **+₹46,640** | −₹55,433 |
| **Mumbai** | 36.7 | 39.0 | −₹30,530 | −₹117,197 |
| **Hyderabad** | 21.5 | 37.6 | −₹221,347 | −₹258,490 |
| **Gurugram** | 21.1 | 39.6 | −₹240,784 | −₹291,421 |
| **All Cities** | **30.5** | **38.9** | **−₹446,229** | **−₹722,644** |

**Proposed 8-week paid-fee trial *(recommendation)*:**
- **Run window:** Charge ₹25 night fee to all users from **1 January 2027**, with a **formal review on 26 February 2027** (8 weeks). Agree on the accounting refund rule (Option B vs Option C) before the review.
- **Measurable stop rule:** At the 26 February 2027 review, keep a city's night stores open only if trailing 4-week volume reaches at least **39 delivered orders/store-night** (Option B break-even; **47** if Option C is adopted). Cities below the threshold should pause night operations or cut to fewer night stores.

---

## Key Risks & Limitations

- **Refund rule assumption:** `cost_sheet.json` specifies no refund rule. Switching from Option B (22% of refund) to Option C (100% of refund) pushes Bengaluru from an estimated **+₹46,640** profit to a **−₹55,433** loss and raises overall break-even from **38.9** to **46.9** orders/store-night.
- **8-week window:** Results cover only 56 nights; longer-run demand, seasonality, or sustained habits are unobserved.
- **Unmeasured retention value:** The analysis does not capture future lifetime value or whether night access keeps users active on the platform over time.
- **Removing the offer is untested:** Control users never had free delivery. Taking the waiver away from existing `free_delivery` users could reduce demand below control's baseline.
- **Store cost may not be fully avoidable:** Committed leases, staffing, or contracts may prevent saving the full ₹2,300/store/night right away if a store closes at night.
