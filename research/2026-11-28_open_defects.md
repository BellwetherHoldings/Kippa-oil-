# Open defects and limits after the 2026-11-28 audit

Fixed in PR #6: weekly-panel lookahead (entry before EIA publication; replay IC
0.104 -> -0.003 once fixed), DST day-shift on CL=F bars in prop_sizing,
prop-sim DLL on stop-exit days, stop-unaware sizing (new `stop_aware_contracts`).
Fixed in PR #7: the readout sizing table now says it is gap-only.

Still open (not fixed; ordered by trading impact):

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
