# Evidence-based severity rubric v1: re-score of 2026-11-28

**Code:** `src/intelligence/geopolitical/severity_rubric.py`. Inputs live in each event's `rubric` block in `events.json`. The registry switch is `"scoring": "rubric_v1"`. Tests are in `tests/test_severity_rubric.py`.

## Why

The legacy `severity` × `oil_supply_impact` values were set by hand in August 2026, and no source or method was recorded for them. The owner has no new numbers. The rubric replaces them with a function anyone can re-run by hand from dated sources.

## Formula

```
net_kbd   = volume_at_risk_kbd − offsets_kbd                (floor 0)
level     = min(1, net_kbd / 10,900)
severity  = 10 × level × duration × enforcement × trend     (0–10)
score     = severity / 10 × confidence  (× 0.5 if status = monitoring)
geo risk  = 100 × (1 − Π(1 − score))                        (unchanged soft-OR)
```

| Input | Values → multiplier | If unknown |
|---|---|---|
| volume_at_risk (kbd of oil removed from market) | measured | **event unscored** |
| crude_direction | `supply_loss` scored. `ambiguous` (e.g. refinery outages) is unscored for a crude signal | required |
| duration | days 0.4 · weeks 0.7 · months 0.9 · open_ended 1.0. Open-ended means no dated end, or an end more than 6 months away | ×0.7, confidence ×0.80 |
| enforcement | attacks or enforcement within 14 days: 1.0. None: 0.75 | ×0.875, confidence ×0.85 |
| trend (change in kbd at risk vs a prior estimate on the same definition) | ≥ +10% worsening 1.1 · within ±10% stable 1.0 · ≤ −10% improving 0.9 | ×1.0, confidence ×0.90 |
| offsets | `embedded` (the measure already nets bypass routes; cite it) or `kbd` (subtract) | 0 subtracted, confidence ×0.85 |
| volume_alternatives | primary and alternative estimates differ by more than 2× | confidence ×0.70 |
| approximate volume ("about", "roughly") | n/a | confidence ×0.90 |

**Further rules:**
- Any input older than 30 days counts as unknown.
- Every value needs `refs` (url, published, publisher, claim), or validation fails.
- **Scale.** 10,900 kbd is EIA's assessed peak Middle East crude production shut-in of this war (May 2026), from the STEO released 2026-11-10. Severity 10 therefore means as large as the worst point so far. This is a calibration choice the owner can change; it is not a market fact.
- **Multipliers** are rubric constants, documented here and in the code. They were not fitted to prices.

## Re-score on 2026-11-28

| Event | Old (Aug) sev × impact | New severity | Confidence | Score |
|---|---|---|---|---|
| hormuz-closure-2026 | 10 × 10 | **6.49** | 0.70 | 0.454 |
| us-israel-iran-conflict-2026 | 9 × 7 | **1.93** | 0.689 | 0.133 |
| bab-el-mandeb-houthi-blockade-2026 | 8 × 6 | **0.16** | 0.68 | 0.011 |
| russia-refinery-drone-campaign-2026 | 7 × 5 | **unscored**: crude direction ambiguous | — | 0 |
| us-iran-qatar-talks-2026 | 6 × 3 | **unscored**: rubric-exempt catalyst | — | 0 |
| damietta-fsru-strike-2026 | 4 × 2 | **unscored**: gas, no crude volume | — | 0 |
| iran-sanctions-waiver-expiry-2026 | 5 × 6 | **unscored**: no dated source; Iranian loss is scored under the conflict event | — | 0 |
| uae-iran-trade-severance-2026 | 6 × 2 | **unscored**: no dated source, no crude volume | — | 0 |

Geo risk = 100 × (1 − 0.546 × 0.867 × 0.989) ≈ **53**. The legacy score was about 94.

### Hormuz (severity 6.49, confidence 0.70)

- **Volume:** 20,565 − 13,493 = **7,072 kbd**.
  - Pre-war base: Hormuz clearance 17,149 plus Fujairah/Oman terminals 3,416. Current: Hormuz clearance plus Gulf of Oman terminal loadings, 7-day average to 2026-11-25 (Kpler 27 Nov).
  - Gulf of Oman ship-to-ship transfers and the bypass terminals are already in the measure, so offsets = embedded.
  - **Caveat:** Kpler's latest 7 days are confirmed floors and "have typically settled 1.5 to 2 times higher". This loss is therefore likely overstated.
- **Alternative estimate:** EIA puts October Middle East production shut-ins at 2,500 kbd (STEO, 2026-11-10). That is a different measure (production, whole region). The ratio of 2.8× triggers the conflict penalty (×0.70).
- **Prior estimate:** 20,564 − (9,376 + 4,610) = 6,578 kbd (Kpler 20 Nov). That is +7.5%, so the trend is stable (×1.0).
- **Duration: open-ended** (×1.0).
  - Iran: "Neither will the Strait of Hormuz be reopened…" (Reuters, 2026-11-27).
  - Araghchi: conditions-based reopening only (Reuters, 2026-11-26).
  - EIA expects non-Iran Middle East output back only by end-2Q27.
- **Enforcement: active** (×1.0). CENTCOM disabled the M/V Pacific Archer on 2026-11-27, and Kpler counts 45 attacks on ships since 1 Oct.
- **Math:** 10 × 7,072/10,900 = 6.49. Confidence 0.70 (conflict penalty only).

### US–Israel–Iran conflict, Iranian supply only (severity 1.93, confidence 0.689)

- **Volume:** Kpler (27 Nov) says "Iranian crude output is about 2.1 mbd, roughly half the pre-war level", so the loss is about **2,100 kbd**.
  - Flagged approximate (×0.90).
  - Kpler's Hormuz measures exclude Iranian-origin cargo, so this does not double count.
- **Duration: open-ended.** EIA: "exports from Iran … remain constrained through the forecast period".
- **Enforcement: active.** CENTCOM, 2026-11-27.
- **Unknowns:** trend (×0.90) and offsets (×0.85).
- **Math:** 10 × 2,100/10,900 = 1.93. Confidence 0.9 × 0.85 × 0.9 = 0.689.

### Bab el-Mandeb / Red Sea (severity 0.16, confidence 0.68)

- **Volume:** Red Sea exports 2,802 − 2,574 = **228 kbd** (Kpler 27 Nov). The prior week was 3,132, above pre-war, so its shortfall was 0 and the trend is worsening (×1.1).
- **Duration:** unknown (×0.7, confidence ×0.8). **Offsets:** unknown (confidence ×0.85).
- **Enforcement: active**, based on the Houthi attacks on Saudi energy sites on 25–26 Nov (Saudi Ministry of Energy confirmed Jazan casualties). UKMTO (via AGBI, 2026-11-25) has corroborated no attack on commercial shipping since 24 Aug.
- **Math:** 10 × 228/10,900 × 0.7 × 1.0 × 1.1 = 0.16.
- **Unscored tail risk, shown in the readout:**
  - Yanbu loaded about 2.7 mbd in November.
  - A Petroline outage would flip Kpler's 2027 surplus into deficit.
  - The Ras Tanura (550 kbd) and Jazan (400 kbd) refineries were attacked.

### Russian refineries (unscored)

Reuters' sources (2026-11-18, via the Kyiv Independent) say processing fell from about 700k t/d to about 400k t/d (about 3 mb/d). Kpler (20 Nov) says diesel tightened.

This is a shock to refined products. Lower runs free crude for export, which is bearish for crude, while strikes on ports restrict exports, which is bullish. No source quantifies a crude production or export cut, so the event is not scored for a WTI signal.

## Sources

- **Kpler media briefing, 27 Nov 2026** (flow data to 25 Nov): https://marketing.kpler.com/hubfs/Media%20Briefings%20pdfs/Kpler%20media%20briefing%2027%20Nov%202026.pdf
- **Kpler media briefing, 20 Nov 2026:** https://marketing.kpler.com/hubfs/Media%20Briefings%20pdfs/Kpler%20media%20briefing%2020%20Nov%202026.pdf
- **EIA STEO, released 10 Nov 2026:** https://www.eia.gov/outlooks/steo/report/global_oil.php
- **Reuters (via Investing.com), 27 Nov 2026:** https://www.investing.com/news/commodities-news/us-disables-ship-trying-to-leave-iran-as-tehran-vows-to-confront-blockade-5053767
- **Reuters (via The Times of Israel), 26 Nov 2026:** https://www.timesofisrael.com/liveblog_entry/irans-fm-qatari-and-pakistani-mediators-still-transmitting-messages-between-iran-and-us/
- **AGBI citing UKMTO, 25 Nov 2026:** https://www.agbi.com/shipping/2026/11/yemen-seeks-help-to-protect-red-sea-oil-shipping-route/
- **Kyiv Independent reporting Reuters, 19 Nov 2026:** https://kyivindependent.com/ukrainian-strikes-cut-russian-oil-refinery-processing-by-45-reuters-reports/

## Overrides

- **Format:** `rubric.override = {severity, by, at, reason}`, plus the same entry appended to `rubric.override_log`. Validation fails without the log entry or with an empty reason.
- **Effect:** the computed severity is still shown alongside the override, the confidence stays as computed, and the geo engine warns every run.
- **Status:** none are set today. The owner has no independent numbers.
