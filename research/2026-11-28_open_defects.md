# Open defects and limits after the 2026-11-28 audit

Fixed in PR #6: weekly-panel lookahead (entry before EIA publication; replay IC
0.104 -> -0.003 once fixed), DST day-shift on CL=F bars in prop_sizing,
prop-sim DLL on stop-exit days, stop-unaware sizing (new `stop_aware_contracts`).
Fixed in PR #7: the readout sizing table now says it is gap-only.

## Status update 2026-11-29 (branch kippa-defects-2-9)

| # | Status | Fix |
|---|---|---|
| 1 | OPEN (finding, not a bug) | No edge — see research/2026-11-29_candidate_sweep.md |
| 2 | FIXED | `gate_sweep` adds `walk_forward_gate` (gate chosen on prior weeks only, re-chosen yearly) and flags the per-gate table/recommended_gate as in-sample |
| 3 | FIXED | `price_momentum` v1.1 uses one source only (newest source if >= 260 closes, else the longest single series, with a warning); no RWTC/CL=F splice |
| 4 | FIXED | `prop_sizing.market_stats` drops weekend gaps whose next session is a CL roll session; reports `wk_excluded_roll_sessions` |
| 5 | FIXED | `src/data/cme_calendar.py`: NYMEX holiday set (MLK, Presidents', Good Friday, Memorial, Juneteenth from 2022, Jul 4, Labor, Thanksgiving, Christmas, New Year, with observance) used by edge_test and prop_sizing. Holiday list [unverified] against CME's yearly page; one-off closures not modelled |
| 6 | FIXED | geo engine: instrument staleness warns only for scored events; unscored events carry `instrument_notes` |
| 7 | FIXED | composite: when the geo rubric scores a Hormuz volume loss, `chokepoint_capacity` keeps only its trend tilt (`level_counted_in`) |
| 8 | FIXED | readout event table shows the rubric measurement date and its basis; legacy date kept as `legacy_severity_assessed` |
| 9 | PARTLY FIXED | event_calendar.json: 2027 FOMC dates (Fed page, 2026-11-29); STEO 12:00-12:15 ET and COT 15:30 ET times verified; `known_unknowns` (COT after 2026-12-28, next OPEC+ date, FOMC time) carried into every plan. Still hand-maintained |
| 10 | OPEN — Jakob | ETF MCL commission, Phidias target / weekly rule unverified |

## Original list (2026-11-28)

Still open at that time (ordered by trading impact):

| # | Where | Defect | Impact |
|---|---|---|---|
| 1 | Kippa direction gate | No demonstrated edge (research/2026-11-28_edge_test.md) | Direction is context only |
| 2 | `src/engines/backtesting/gate_sweep.py` | Tunes the gate on the full sample (in-sample) | Its "best gate" is optimistic; use edge_test walk-forward instead |
| 3 | `price_momentum` engine | Splices EIA RWTC spot history with CL=F futures | Small level/roll discontinuity in momentum |
| 4 | `prop_sizing` weekend-gap stats | Computed on the continuous CL=F series, so roll weekends inflate gaps | Conservative (sizes smaller), not dangerous |
| 5 | `edge_test` roll calendar | CME last-trade rule approximated (weekends + Jan 1/Jul 4/Dec 25 only) | A roll can be off by a day around other holidays |
| 6 | geo engine instrument warnings | Still fire for events the rubric leaves unscored | Noise in the warnings list |
| 7 | `chokepoint_capacity` vs geo rubric | Hormuz/Bab el-Mandeb flows feed both components | Partial double-count of the same supply loss in the composite |
| 8 | readout event table | "Severity last assessed" column shows the legacy hand-set date even in rubric mode | Cosmetic / misleading |
| 9 | config/event_calendar.json | Hand-maintained; no events after 2027-01-27; STEO/FOMC/COT times unverified | Plan flags "unknown" past the last sourced date |
| 10 | prop facts | ETF commission per MCL and Phidias profit target / weekly rule unverified | Cost assumption uses Phidias $0.94/side + 1 tick |
