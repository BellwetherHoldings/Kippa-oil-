# Candidate strategy sweep — MCL, walk-forward, costs included (2026-11-29)

**Verdict: no candidate shows an edge.** 0 of 9 families has a positive out-of-sample
mean under stress costs with a two-sided p below the Bonferroni threshold 0.05/9 = 0.0056.
31 in-sample parameter configurations plus 3 baselines were tried. The best-looking
family (cot_contrarian, +$4.60/trade base, t 0.24, p 0.81) is indistinguishable from zero.

Code: `src/engines/backtesting/candidate_sweep.py` · raw results:
`research/2026-11-29_candidate_sweep.json` · tests: `tests/test_candidate_sweep.py`.

## Framework (same as research/2026-11-28_edge_test.md)

- Prices: Yahoo CL=F daily 2010-01-04 .. 2026-11-27 (4,252 bars, delayed third-party), additive
  back-adjustment; roll sessions from the new CME calendar (`src/data/cme_calendar.py`) replaced
  by the EIA RWTC spot change.
- Entry: close of the first session on/after EIA week-end + 6 days (Thursday), after WPSR
  publication even in holiday weeks. Hold 5 sessions; stop 2 × ATR14 with gap-through fills
  at the open. 1 MCL = $100/pt.
- Costs per round turn: $3.88 base = 2 × $0.94 commission [verified: https://phidiaspropfirm.com/rules,
  2026-11-27] + 1 tick/side slippage [unverified: assumption]; stress $5.88 (2 ticks/side, assumption).
  ETF's MCL commission [unverified].
- Walk-forward: each family's grid was fixed before running. For each test year 2013..2026
  the parameter is chosen on trades entered before that year only (best mean $/trade with >= 30
  trades). Only out-of-sample trades are reported. Baselines have no parameter; they are
  reported over the same 2013+ window.
- ETF DH prop simulation: every weekly start from 2013, stop-aware sizing at the 25% default
  fraction, $1,500 DLL from prior close (intraday), $3,500 EOD trailing locking at $100,100,
  $5,000 target with >= 5 trading days, 252-session timeout [rules verified: config/prop_rules.json,
  2026-11-27].

## Inputs and timing

| Input | Source | Timing rule |
|---|---|---|
| Inventory surprise z | EIA WCESTUS1 vs prior-5y same week (data/inventory_surprise.csv) | published Wed 10:30 ET (Thu in holiday weeks); used at Thursday close |
| Post-EIA reaction | adjusted close(entry) − close(entry − 2), in ATR14 units | includes the release session |
| CFTC COT noncommercial net % OI | https://publicreporting.cftc.gov/resource/6dca-aqww.json, NYMEX WTI 067651, last report 2026-11-17 | report dated T used only when T + 7 d ≤ entry; z over the prior 156 reports |
| Curve slope (C1 − C2)/C1 | EIA RCLC1d / RCLC2d public history files | prior session's settlement; **series ends 2024-04-05**, so curve tests stop there |
| Trend | sign of the N-session adjusted change | through the entry close |

Not testable with the data on hand: intraday or session-of-day effects (Yahoo keeps only
about 60 days of 30-minute bars). Not attempted rather than approximated.

## Results (out-of-sample, 1 MCL)

| Strategy | n (OOS) | Hit | $/trade base | $/trade stress | t | p (2-sided) | OOS window | DH pass | DH DLL fail | DH trailing fail | DH timeout | DH median sessions to pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| inventory_follow | 142 | 0.43 | -58.78 | -61.33 | -1.77 | 0.0767 | 2013-01 .. 2026-11-05 | 0.0 | 0.074 | 0.0 | 0.926 | — |
| inventory_fade | 358 | 0.506 | -1.27 | -3.75 | -0.07 | 0.9442 | 2013-01 .. 2026-10-08 | 0.044 | 0.0 | 0.298 | 0.658 | 186 |
| post_eia_reversion | 232 | 0.526 | -2.96 | -5.39 | -0.15 | 0.8808 | 2013-01 .. 2026-11-05 | 0.0 | 0.0 | 0.105 | 0.895 | — |
| post_eia_continuation | 372 | 0.484 | -3.38 | -5.82 | -0.19 | 0.8493 | 2013-01 .. 2026-11-19 | 0.076 | 0.03 | 0.291 | 0.603 | 181 |
| cot_contrarian | 272 | 0.529 | 4.6 | 2.08 | 0.24 | 0.8103 | 2013-01 .. 2026-11-19 | 0.018 | 0.0 | 0.065 | 0.917 | 230 |
| cot_follow | 109 | 0.477 | -13.63 | -16.2 | -0.55 | 0.5823 | 2013-01 .. 2026-01-15 | 0.0 | 0.0 | 0.061 | 0.939 | — |
| curve_carry | 503 | 0.495 | -16.19 | -18.67 | -1.2 | 0.2301 | 2013-01 .. 2024-03-28 | 0.032 | 0.002 | 0.325 | 0.641 | 179 |
| trend_tsmom | 625 | 0.494 | -0.36 | -2.84 | -0.03 | 0.9761 | 2013-01 .. 2026-11-19 | 0.099 | 0.074 | 0.145 | 0.681 | 176 |
| trend_x_inventory | 107 | 0.486 | -9.58 | -12.14 | -0.3 | 0.7642 | 2013-01 .. 2026-08-20 | 0.0 | 0.0 | 0.0 | 1.0 | — |
| always_long (baseline) | 626 | 0.494 | -15.24 | -17.71 | -1.09 | 0.2757 | 2013-01 .. 2026-11-19 | 0.017 | 0.073 | 0.393 | 0.517 | 173 |
| always_short (baseline) | 625 | 0.482 | -2.14 | -4.65 | -0.15 | 0.8808 | 2013-01 .. 2026-11-19 | 0.084 | 0.074 | 0.468 | 0.374 | 155 |
| kippa_reduced (baseline) | 322 | 0.466 | -15.72 | -18.2 | -0.79 | 0.4295 | 2013-01 .. 2026-11-19 | 0.021 | 0.036 | 0.212 | 0.731 | 157 |

DH columns are fractions of start weeks; "timeout" = neither passed nor failed within 252
sessions. Median sessions to pass counts passing starts only.

Parameters chosen each year are in the JSON (`param_by_year`). Notable: trend_tsmom flipped
between N = 10, 20 and 50; inventory_fade switched from 0.5 to 1.5 in 2025. A parameter that
keeps moving is itself a sign there is nothing stable to tune.

## Re-run of the 2026-11-28 edge test with the new roll calendar

`research/2026-11-29_edge_test_rerun.json` (same code; only the holiday calendar changed):

| Strategy | 11-28 $/trade | 11-29 $/trade | n |
|---|---|---|---|
| kippa_reduced | −10.17 | −9.90 | 364 |
| inventory_only | −21.46 | −21.23 | 409 |
| always_long | −17.00 | −16.85 | 693 |
| trend_20d | +1.83 (t 0.14) | +4.43 (t 0.33) | 693 |
| Kippa walk-forward OOS | −32.37 (186) | −17.62 (205) | — |

The walk-forward OOS figure moved by $15/trade from a calendar change that moved a few
roll days. That sensitivity is further evidence that the Kippa gate result is noise, not a
small real edge.

## What this means

- None of these rules should be traded as a systematic edge. The honest best case for each
  is "zero minus costs".
- For prop evaluations, pass rates of 0–10% with 25% sizing mean a rule-based weekly MCL swing
  is not a path to the $5,000 DH target on its own. Every strategy, including the baselines,
  times out most of the time at that size.
- Anything Jakob trades is discretionary. Kippa's role stays context + risk + rules.
