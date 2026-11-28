# Registry refresh from dated sources: 2026-11-28

**Scope.** Geopolitical events and chokepoint capacity in `src/intelligence/geopolitical/events.json`. Every change cites a dated source (`source_refs`). Severities and oil-supply-impact scores were **not** re-assessed.

## Sources used (all opened directly on 2026-11-28)

| Publisher | Published | URL | Used for |
|---|---|---|---|
| Kpler media briefing (flow data to 2026-11-25) | 2026-11-27 | https://marketing.kpler.com/hubfs/Media%20Briefings%20pdfs/Kpler%20media%20briefing%2027%20Nov%202026.pdf | Hormuz capacity (9,507 / 17,149 kbd = 55%); attacks since 1 Oct; Red Sea exports; Houthi strikes on Saudi sites |
| Kpler media briefing (flow data to 2026-11-18) | 2026-11-20 | https://marketing.kpler.com/hubfs/Media%20Briefings%20pdfs/Kpler%20media%20briefing%2020%20Nov%202026.pdf | Prior-week corroboration (9,376 / 17,148 kbd); Russian refinery strikes on 19 Nov |
| Reuters (via Investing.com) | 2026-11-27 | https://www.investing.com/news/commodities-news/us-disables-ship-trying-to-leave-iran-as-tehran-vows-to-confront-blockade-5053767 | Iran says Hormuz stays shut; US disabled a blockade runner |
| Reuters (via The Times of Israel) | 2026-11-26 | https://www.timesofisrael.com/liveblog_entry/irans-fm-qatari-and-pakistani-mediators-still-transmitting-messages-between-iran-and-us/ | Qatar/Pakistan mediation continues |
| Reuters (via Investing.com) | 2026-11-10 | https://www.investing.com/news/commodities-news/irans-top-security-official-says-no-talks-underway-with-us-5016341 | No direct US–Iran talks |
| AGBI, citing UKMTO | 2026-11-25 | https://www.agbi.com/shipping/2026/11/yemen-seeks-help-to-protect-red-sea-oil-shipping-route/ | Bab al-Mandab traffic almost a quarter below pre-blockade; no corroborated attacks since 24 Aug |

## Decisions

- **Hormuz capacity: new observation dated 2026-11-25, 55%.** This is Kpler's own stated percentage, cross-checked by `capacity_basis` (9,507 / 17,149 = 55.4%).
  - Definition caveat: the previous 45% (2026-08-20) was a blended volume estimate, so part of the move may be definitional.
  - `military_risk` is supported by Kpler's attack counts.
  - `insurance_risk` and `expected_supply_impact` are carried forward unsourced, and the summary says so.
  - **Confidence policy:** a single primary quantitative source with a prior-week corroboration gets 0.7. That equals the highest confidence previously used for a volume-based Hormuz read (2026-08-04 to 08-07).
- **Bab el-Mandeb capacity: left stale (last observation 2026-08-21).** The registry's Bab el-Mandeb series is tanker-specific. The sources available today are not:
  - UKMTO: all-vessel traffic about a quarter below pre-blockade.
  - JMIC/S&P: about 28–34 transits/day against a 61/day 2023 baseline.
  - Kpler: Red Sea exports at 92%, which is mostly Yanbu and not a strait transit measure.
  
  Mapping any of these onto the old series would invent a number.
- **Events re-confirmed from sources:** `last_update` moved to the newest `source_refs.published`. `severity_last_assessed` keeps the old date.
  - hormuz-closure-2026: 2026-11-27
  - us-israel-iran-conflict-2026: 2026-11-27
  - us-iran-qatar-talks-2026: 2026-11-26 (still monitoring)
  - bab-el-mandeb-houthi-blockade-2026: 2026-11-27
  - russia-refinery-drone-campaign-2026: 2026-11-20
- **Left stale (no dated source found today):**
  - damietta-fsru-strike-2026
  - iran-sanctions-waiver-expiry-2026, including its OFAC instrument block
  - uae-iran-trade-severance-2026
  - The Oman-channel instrument on us-iran-qatar-talks-2026
  
  Their warnings keep firing.
- **Not added:** the Houthi strikes on Saudi energy sites (Ras Tanura claim on 25 Nov; Jazan refinery on 26 Nov, per media reports summarised by Kpler). They are recorded as evidence on the Bab el-Mandeb event. A new scored event needs an owner-set severity.
