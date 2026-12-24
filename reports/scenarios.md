# Scenario Memo — Estimated Night P&L (All Users Paying ₹25 Night Fee)

> **⚠ ESTIMATE ONLY:** The figures below are **counterfactual estimates**, not observed totals. They scale `control`-group night behaviour (`₹25.00` delivery fee) to all **42,000** assigned users across **56 nights** (`2026-09-28` to `2026-11-22`).

---

## 1. Headline 8-Week Night P&L Comparison (42,000 Users, 16 Night Stores, 56 Nights)

| Scenario | Est. Orders | Gross GMV | Delivery Fees | Net Rev (Opt B) | Rider + Pkg | Var. CM (Opt B) | Fixed Store Cost | **Night P&L (Opt B)** | **Night P&L (Opt C)** | **Night P&L (57n, Opt B)** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Estimate: All users pay ₹25** (`control` × 42k) | 27,305 | ₹12,957,590.86 | ₹682,635.63 | ₹3,389,423.89 | ₹1,774,852.65 | ₹1,614,571.25 | ₹2,060,800.00 | **−₹446,228.75** | −₹722,643.83 | −₹483,028.75 |
| Actual blended (50/50 experiment) | 29,343 | ₹13,940,154.26 | ₹339,725.00 | ₹3,253,201.95 | ₹1,907,295.00 | ₹1,345,906.95 | ₹2,060,800.00 | **−₹714,893.05** | −₹1,010,511.71 | −₹751,693.05 |
| **Estimate: All users free delivery** (`free_delivery` × 42k) | 31,362 | ₹14,913,589.67 | ₹0.00 | ₹3,118,245.50 | ₹2,038,506.97 | ₹1,079,738.54 | ₹2,060,800.00 | **−₹981,061.46** | −₹1,295,705.30 | −₹1,017,861.46 |

### Key Takeaways (Estimated)
- **Even if every user paid the ₹25 night fee**, estimated night P&L remains negative at **`−₹446,228.75`** (Opt B; **`−₹722,643.83`** Opt C) over 8 weeks — though it reduces the loss by **`+₹268,664.30`** vs the actual 50/50 test (`−₹714,893.05`) and **`+₹534,832.71`** vs an estimated all-free-delivery rollout (`−₹981,061.46`).
- **Estimated per-order economics (all-paid):** Var. CM = **`₹59.13/order`** (Opt B) / **`₹49.01/order`** (Opt C). Fixed store cost (`₹2,060,800`) averages **`₹75.47/order`** → net **`−₹16.34/order`** (Opt B).
- **Break-even volume threshold (estimated):** At `control`'s variable margin, a night-enabled store needs **`38.9` delivered orders/store/night** (Opt B; **`46.9`** Opt C) just to cover `₹2,300/store/night`. Estimated all-paid average is **`30.5` orders/store/night** (`78.3%` of Opt B break-even).

---

## 2. Estimated All-Paid Night P&L by City (4 Night Stores × 56 Nights = ₹515,200/city)

| City | Total Users | Est. Night Orders | Est. Ord / Store-Night | Var. CM / Ord (Opt B) | Var. CM Total (Opt B) | Fixed Store Cost | **Est. P&L (Opt B)** | **Est. P&L (Opt C)** | BE Ord / Store-Night (B) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bengaluru | 14,374 | 9,552 | 42.6 | ₹58.82 | ₹561,840.40 | ₹515,200.00 | **+₹46,640.40** | −₹55,432.54 | 39.1 |
| Gurugram | 7,527 | 4,727 | 21.1 | ₹58.06 | ₹274,415.70 | ₹515,200.00 | **−₹240,784.30** | −₹291,420.55 | 39.6 |
| Hyderabad | 7,458 | 4,809 | 21.5 | ₹61.10 | ₹293,852.79 | ₹515,200.00 | **−₹221,347.21** | −₹258,489.78 | 37.6 |
| Mumbai | 12,641 | 8,220 | 36.7 | ₹58.96 | ₹484,669.75 | ₹515,200.00 | **−₹30,530.25** | −₹117,197.14 | 39.0 |

*Note: Sum of city-level estimates may differ slightly from §1's pooled scaling by <₹2k due to tiny random city-share differences (`|SMD| <= 0.013`) between `control` and total users.*

---

## 3. Key Assumptions & Why Actual Outcomes Could Differ

1. **Linear scaling of `control` behaviour:** Assumes `free_delivery` users would order at `control`'s exact frequency (`0.6501` night orders/user over 8 weeks), AOV (`₹474.54`), discount rate, and refund rate if charged `₹25`.
2. **Novelty & post-test retention:** The experiment's weekly lift fell to **`−0.03%`** by W16 (`p = 0.9951`). If permanent free delivery genuinely has zero steady-state lift, the actual all-free-delivery P&L could converge toward `control`'s volume at `₹0` fee — substantially worse than the 8-week average shown above!
3. **No fixed-cost or store-count change:** Keeps all 16 night-enabled stores open 56 nights (`₹2,300/store/night`). Closing unprofitable stores or flexing hours would change fixed costs dramatically.
4. **Refund rule sensitivity:** `cost_sheet.json` specifies no refund rule; Option C reduces every scenario's estimated P&L further.
5. **No rider capacity/surge effects:** Uses flat `₹58/order` rider cost regardless of volume.
6. **Excludes day-time halo or cannibalisation:** Night P&L only (experiment showed no statistically significant day-order cannibalisation; day margins are positive).
