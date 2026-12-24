# CFO Memo — Zippto Night Delivery & Free-Delivery Offer

**Date:** 24 December 2026  
**Period analysed:** 28 September – 22 November 2026 (8 weeks / 56 nights; 42,000 assigned users; 16 night-enabled stores)  
**Sources:** `reports/answers.md`, `reports/experiment.md`, `reports/scenarios.md` *(all scenario and break-even figures below are **estimates**)*

---

## Decision

**Recommendation: End free night delivery and charge the ₹25 night delivery fee to all users.**

**Ending free delivery alone will not make night delivery profitable overall.** Over the 8-week test, night delivery lost **₹714,893** (Option B). Even if every user paid the ₹25 night delivery fee (estimated from control-group behaviour), nights would still lose an **estimated ₹446,229** across all four cities combined (**−₹722,644** under Option C).

**City check at the ₹25 night delivery fee *(estimate, control-group behaviour)*:**
- **Under Option B, Bengaluru is the only city already expected to break even** (**42.6** expected vs **39.1** break-even orders/store-night; estimated **+₹46,640** over 8 weeks).
- **Mumbai** is slightly below break-even (**36.7** vs **39.0**; est. **−₹30,530**). **Hyderabad** (**21.5** vs **37.6**; est. **−₹221,347**) and **Gurugram** (**21.1** vs **39.6**; est. **−₹240,784**) are far below.
- **Under Option C (100% of refunds deducted), no city is expected to break even.**

---

## Evidence

1. **Night delivery loses money today (after store cost).** Night contribution margin is **−₹24.36 per order** after fixed night store cost (₹2,300/store/night, ₹2.06M total), compared with **+₹94.88 per order** during the day. Under Option C, night margin is **−₹34.44 per order** (day **+₹86.76**).
2. **Free delivery destroyed variable margin.** Before fixed store cost, free delivery changed night contribution margin by **−₹12.73 per assigned user** (95% CI: **−₹14.35 to −₹11.14**, *p* < 0.0001; Option C: **−₹13.64**). Waiving the ₹25 night delivery fee cost **−₹16.25/user** on baseline orders while extra orders added only **+₹3.30/user** (+₹0.22/user mix). To break even on waived fees, free delivery needed **+73.2%** lift (Option B; **+104.1%** Option C), far above the **+14.85%** observed.
3. **The order lift faded to zero.** Night order lift fell from **+36.57%** in experiment Week 1 (W9, CI: +26.80% to +46.81%) to **−0.03%** in Week 8 (W16, CI: −7.29% to +7.63%, *p* = 0.9951). The downward trend is confirmed across all tests (*p* ≤ 0.0039).

---

## Next Step: 8-Week Trial & Per-City Stop Rule *(Recommendation)*

Charge the **₹25 night delivery fee** to all users in a **time-limited 8-week trial from 1 January to 25 February 2027** (56 nights), with a **review date of 25 February 2027**. Agree on the refund accounting rule (Option B vs Option C) before the review.

- **Expected role by city:** Confirm whether **Bengaluru** holds above break-even with the fee restored to all users; test whether **Mumbai** closes its narrow gap; put **Hyderabad** and **Gurugram** on watch for closure unless volume rises sharply.
- **Stop rule (evaluated on 25 February 2027 using trailing 4-week average delivered orders/store-night):** **Close night service** in any city that finishes below its break-even target below.

| City | Expected *(est.)* | Stop Rule: Opt B BE *(est.)* | Stop Rule: Opt C BE *(est.)* | Est. 8-Wk P&L *(Opt B / Opt C)* | Action on 25 Feb 2027 if Missed |
| --- | ---: | ---: | ---: | ---: | --- |
| **Bengaluru** | **42.6** | **39.1** | 47.8 | **+₹46,640** / −₹55,433 | Close night service in Bengaluru |
| **Mumbai** | 36.7 | **39.0** | 47.5 | −₹30,530 / −₹117,197 | Close night service in Mumbai |
| **Hyderabad** | 21.5 | **37.6** | 43.1 | −₹221,347 / −₹258,490 | Close night service in Hyderabad |
| **Gurugram** | 21.1 | **39.6** | 48.6 | −₹240,784 / −₹291,421 | Close night service in Gurugram |
| **All Cities** | **30.5** | **38.9** | 46.9 | **−₹446,229** / −₹722,644 | — |

---

## Key Risks & Limitations

- **Refund rule assumption:** `cost_sheet.json` specifies no refund rule. Switching from Option B (22% of refund) to Option C (100% of refund) turns Bengaluru from an estimated **+₹46,640** profit into a **−₹55,433** loss and raises every city's break-even target.
- **8-week window:** Results cover only 56 nights; longer-run demand, seasonality, or sustained habits are unobserved.
- **Unmeasured retention value:** The analysis does not capture future lifetime value or whether night access keeps users active on the platform over time.
- **Removing the offer is untested:** Control users never had free delivery. Taking the waiver away from existing `free_delivery` users could reduce demand below control's baseline.
- **Store cost may not be fully avoidable:** Committed leases, staffing, or contracts may prevent saving the full ₹2,300/store/night right away if night service closes in a city.
