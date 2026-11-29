# Overnight build and plan — 2026-11-29 (written 01:50 CT)

Jakob, 01:32 CT: "Keep going while I sleep just build and plan." Nothing was merged.
No order, broker or execution code exists or was added. Every order stays manual.

## 1. Defaults I assumed (all yours to change)

| Setting | Assumed default | Where |
|---|---|---|
| Risk fraction per stop-out | 25% of the drawdown buffer (stop-aware sizing) | config/plan_policy.json, src/cli/plan.py --fraction |
| Kippa direction for entries | **OFF**: composite is context only; the plan says NO TRADE even if fresh and non-neutral | config/plan_policy.json use_kippa_direction_for_entries=false |
| Blackout windows (Kippa policy, not firm rules) | WPSR ±30 min; STEO ±30 min around 12:00 ET; FOMC −30/+60 min around 14:00 ET [time unverified]; OPEC+ whole day; COT informational | config/event_calendar.json |
| Stop | 2 × ATR14, never shrunk; 0 contracts = untradeable | trade_plan.py |
| Costs | $3.88/MCL round turn = 2 × $0.94 [verified: https://phidiaspropfirm.com/rules, 2026-11-27] + 1 tick/side slippage [unverified: assumption]; ETF commission [unverified] | edge_test.COST_SOURCES |

## 2. Built tonight

**PR #8 — defects 2–9** (https://github.com/BellwetherHoldings/Kippa-oil-/pull/8)
- The gate sweep now chooses the gate walk-forward. Result: 190 OOS trades from 2016-07, hit 46.8%, mean −0.1%/trade, PF 0.975. The in-sample table is flagged as in-sample.
- price_momentum no longer splices RWTC spot and CL=F futures.
- Weekend-gap stats exclude CL roll sessions (4 excluded in the current 1-year window).
- New CME/NYMEX holiday calendar and CL last-trade rule. The holiday list is [unverified] against CME's own page.
- Geo instrument warnings now fire only for scored events.
- Hormuz is no longer counted twice. chokepoint_capacity keeps only its trend tilt (−0.15, "more open") when the rubric already scores Hormuz volume. The composite moved from +0.036 to −0.006.
- The readout shows the rubric measurement date.
- The event calendar now has 2027 FOMC dates and verified STEO and COT times, plus a known_unknowns list.

**PR — candidate sweep and this plan** (branch kippa-candidate-sweep, stacked on #8)
- src/engines/backtesting/candidate_sweep.py: 9 families, walk-forward, Bonferroni, ETF DH sim.
- The edge test was re-run with the new calendar.
- config/plan_policy.json: Kippa direction off for entries by default.
- Plans quote the newest verdicts.

## 3. Candidate results: no edge anywhere

0 of 9 families survives. The rule: OOS mean > 0 under stress costs AND p < 0.0056 (Bonferroni over 9 families; 31 in-sample configurations plus 3 baselines tried). The full method is in research/2026-11-29_candidate_sweep.md.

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

## 4. Data as of this run (refresh at 01:47 CT; all refresh steps ok)

#### Input freshness

| Component | as_of | Days old | Stale (>10d) |
|---|---|---|---|
| geopolitical_risk | 2026-11-27 | 2 | no |
| chokepoint_capacity | 2026-11-25 | 4 | no |
| inventory_surprise | 2026-11-20 | 9 | no |
| price_momentum | 2026-11-27 | 2 | no |
| supply_chain_stress | 2026-11-20 | 9 | no |
| market_sentiment | 2026-11-17 | 12 | YES |
| macro_conditions | 2026-11-27 | 2 | no |
| signal_log newest row | 2026-11-28T17:31:09+00:00 | 1 | no |

- CFTC: the newest report is dated 2026-11-17. The next release is **Mon Nov 30, 3:30 pm ET (2:30 pm CT)**, delayed for the holiday [verified: CFTC release schedule, 2026-11-29].
- EIA: the newest WPSR week ends 2026-11-20. The next WPSR is **Wed Dec 2, 10:30 ET (9:30 CT)**, for the week ending Nov 27.
- The EIA STEO futures series (RCLC1/2) ended 2024-04-05, so there is no live curve input.

## 5. The week of Nov 30

| When (CT) | Event | What it means for the plan |
|---|---|---|
| Sun Nov 29 (all day) | OPEC+: 42nd ONOMM + 69th JMMC + monthly meeting of the seven countries [source: https://www.opec.org/pr-detail/2033620-1-november-2026.html] | Outcome **not published** as of 01:45 CT. Pre-meeting press (Al Arabiya citing Bloomberg sources, 2026-11-29) expected quotas unchanged for Q1 2027; that is unconfirmed. Treat the Sunday 5 pm CT Globex open as a gap event. Don't carry a position into it. Read the OPEC press release before Monday. |
| Mon Nov 30, 2:30 pm | CFTC COT (delayed) | Refreshes market_sentiment. inventory_surprise turns 10 days old the same day; the limit is "more than 10". |
| Tue Dec 1 | — | inventory_surprise is 11 days old, so the readout is STALE again until the WPSR |
| Wed Dec 2, 9:30 (blackout 9:00–10:00) | EIA WPSR | The first chance at a fully fresh readout. Run `python src/cli/brief.py` after 10:00 CT. |
| Thu Dec 3 | — | The tested entry timing (Thursday close). No systematic entry with the defaults. |
| Fri Dec 4, 2:30 pm | CFTC COT | Informational |
| Next week | STEO Tue Dec 8 (~11:00 CT); FOMC Wed Dec 9 (statement time [unverified], customarily 1:00 pm CT) | Blackouts per policy |

**ETF weekly-trade rule [verified: ETF ToS, 2026-11-27]:** you need at least 1 genuine trade in the calendar week Nov 30 – Dec 6, or the self-serve trading-break form (once per quarter). Scratch trades don't count. If you have no discretionary setup you believe in, file the form. Kippa will not manufacture a trade.

**If you do trade discretionarily this week:**
- Size from the plan's table: ETF DH 1 MCL, ETF DTF 1 MCL, Phidias 0 MCL. Those are 25% fraction numbers with an 8.0-pt stop (04 risk including costs).
- Log the trade with `python src/cli/journal.py add ...` so the DLL and trailing headroom stay current.
- Keep ATR-based stops; don't shrink a stop to fit size.

## 6. Morning brief output (run 2026-11-29 01:47 CT, --no-refresh after the 01:47 refresh)

### Kippa trade plan — 2026-11-29

**Decision: NO TRADE**

- readout is STALE — market_sentiment 12d old
- composite -0.006 is inside the ±0.2 gate (neutral) — no direction

> NO CANDIDATE SURVIVES: 0 of 9 families have a positive stress-cost OOS mean with p < 0.0056 (Bonferroni over 9 families; 31 in-sample configurations tried). (see research/2026-11-29_candidate_sweep.md) | NO EDGE: the reduced Kippa gate loses money per trade after costs; baselines: always-long $-16.85, trend-20d $+4.43; walk-forward OOS $-17.62 over 205 trades (see research/2026-11-28_edge_test.md)
> Manual only. Kippa never places, modifies or cancels orders.

Composite -0.006 (neutral), raw gate flat, gate shown: CONTEXT ONLY (suppressed: stale inputs)
CL 83.08 (2026-11-27; Yahoo chart API CL=F (delayed, continuous front month)); ATR14 3.9984; stop 2.0×ATR = 8.0 pts = $800.0/MCL; costs assumed $3.88 RT/MCL

#### Size if a trade were taken (stop-aware, never feeds from Kippa's suggested size)

| Account | Basis | Room to floor | DLL headroom | Contracts | Risk at stop | Binding | Note |
|---|---|---|---|---|---|---|---|
| ETF_DH_100K | assumed fresh account (no journal) | $3,500 | $1,500 | 1 | $804 | gap_engine/risk_budget/stop<DLL |  |
| PHIDIAS_PREMIUM_100K | assumed fresh account (no journal) | $3,000 | none | 0 | $0 | risk_budget | 0 contracts: the ATR stop does not fit the risk budget — untradeable (stop NOT shrunk) |
| ETF_DTF_100K | assumed fresh account (no journal) | $5,000 | none | 1 | $804 | risk_budget |  |

#### Events, next 7 days (sourced dates only)

| Date | Event | Time CT | Blackout (policy) | Source |
|---|---|---|---|---|
| 2026-11-29 | OPEC+: 42nd OPEC and non-OPEC Ministerial Meeting + 69th JMMC + seven-country monthly meeting | — (start time not announced) | whole day | https://www.opec.org/pr-detail/2033620-1-november-2026.html |
| 2026-11-30 | CFTC_COT: COT release (delayed for federal holiday) | 14:30 (verified (CFTC release schedule page, 2026-11-29)) | none (informational) | https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm |
| 2026-12-02 | WPSR: EIA Weekly Petroleum Status Report | 09:30 (EIA schedule page) | 09:00–10:00 CT | https://www.eia.gov/petroleum/supply/weekly/schedule.php |
| 2026-12-04 | CFTC_COT: COT release | 14:30 (verified (CFTC release schedule page, 2026-11-29)) | none (informational) | https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm |
- Unknown: CFTC COT release dates after 2026-12-28: the CFTC page lists a tentative schedule 'through 2026' only (checked 2026-11-29).
- Unknown: Next OPEC+ meeting after 2026-11-29: OPEC names it in that meeting's closing statement, which was not yet published at 2026-11-29 01:45 CT.
- Unknown: FOMC statement time (customarily 2:00 p.m. ET) is not on the Fed calendar page: unverified.
- Unknown: The Fed page lists no December 2027 meeting; the Oct/Nov 2027 rows carry a 'Monetary Policy Strategy Meeting' label whose attachment is ambiguous in the page markup.
- Blackouts are Kippa policy, not a prop rule; news trading is allowed by ETF and Phidias.

#### Prop requirements

- ETF_DH_100K: weekly trade — At least 1 genuine trade per calendar week; scratch trades to reset the clock do not count; otherwise file the self-serve trading-break form (once per quarter). [verified] → if no qualifying setup appears this week, file ETF's self-serve trading-break form (once per quarter). Do NOT place a scratch trade: ETF says those do not count.
- ETF_DH_100K: funded ATD = day realized ≥ $250 and ≥ 30% of best day; [8, 10, 10, 10] per cycle [verified]
- PHIDIAS_PREMIUM_100K: funded consistency — best day ≤ 30% of total profit [verified]
- ETF_DTF_100K: weekly trade — At least 1 genuine trade per calendar week (ETF ToS). [verified] → if no qualifying setup appears this week, file ETF's self-serve trading-break form (once per quarter). Do NOT place a scratch trade: ETF says those do not count.
- ETF_DTF_100K: funded ATD = day realized ≥ $500 and ≥ 50% of best day; [20] per cycle [verified]

#### Checklist

- [ ] Readout run today and header read (STALE = context only)
- [ ] NO TRADE today: readout is STALE — market_sentiment 12d old | composite -0.006 is inside the ±0.2 gate (neutral) — no direction
- [ ] Weekly-activity rule: check requirements below; never scratch-trade
- [ ] Re-run the brief after the next data refresh (CFTC COT / WPSR)

## 7. Decisions waiting on you

1. **Merge order:** PR #8 (defects), then the candidate-sweep PR. CI is green on both.
2. **Kippa direction:** keep it off for entries (my default), or turn it back on in config/plan_policy.json? The evidence says off.
3. **Risk fraction:** 25% (assumed). At 25%, Phidias Premium sizes to 0 with the current 8-pt stop. At 33% it would be 1 MCL (0.33 × $3,000 = $990 ≥ $803.88 per contract). Raise Phidias to 33%, or accept no Phidias trades at this volatility?
4. **Blackout windows:** keep, widen or drop. Both firms allow news trading.
5. **ETF weekly requirement this week:** take a genuine discretionary trade, or file the trading-break form?
6. **Unverified facts (#10):** confirm ETF's MCL commission, and Phidias's profit target and any weekly-activity rule.
7. **Strategy direction:** no systematic rule tested has an edge. Options: (a) keep Kippa as a risk, rules and calendar tool for discretionary trading; (b) fund a different research avenue with new data (e.g. intraday history, a licensed curve feed), and test it the same honest way; (c) pause evaluations. This is a business call I won't make for you.
