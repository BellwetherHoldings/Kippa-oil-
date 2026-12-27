# Re-verification of every quantitative claim made this session

**Date:** 2026-12-27
**Reason:** One reported finding turned out to be a Pearson correlation quoted
as a Spearman IC. That error was caught only because the finding was
re-derived before being built on. Everything else reported in the same session
was then re-derived the same way, from the data, not from notes.

Every figure below was recomputed from `data/feature_panel.csv`,
`data/inventory_surprise.csv` and `data/wti_prices.csv`. The script for each is
in the commit that added this file.

## Verified — reproduce exactly

| Claim | Reported | Recomputed | Status |
|---|---|---|---|
| Inventory 1-week IC | −0.022 | −0.021536 | exact |
| Drift across halves | +0.052 / −0.087 | +0.0524 / −0.0869 | exact |
| SE(IC) at n=802 | 0.0353 | 0.0353 (simulated 0.0358) | exact |
| `\|IC\|` needed for t=2 | 0.0707 | 0.0707 | exact |
| Weeks to detect IC=0.03 | 4,444 (~85y) | 4,445 (~85y) | exact |
| Weeks to detect IC=0.02 | 10,000 (~192y) | 10,001 (~192y) | exact |
| Saturation `\|z\|≥3` | 4 of 807 (0.5%) | 4 of 807 (0.50%) | exact |
| Clip cannot move the IC | asserted | difference 2.4e−6 | confirmed |
| `inventory_surprise` effective weight | ~31% | 32.5% | confirmed |

### Sign convention, which explains two apparent mismatches

`composite_signal.py` uses `inv_signal = -surprise_z / 3`, because a build is
bearish. Raw `surprise_z → fwd_ret_1w` is **+0.0215**; the published IC of
**−0.022** is the same number measured on the signal. Same for the drift
halves. Both are internally consistent; nothing is wrong here.

### The lookahead demonstration — the most consequential check

Entry offset from the EIA `period` date; publication lands ~5 days after it.

| Entry | n | Spearman IC | t | p |
|---|---|---|---|---|
| period date | 806 | −0.1268 | −3.63 | 0.0003 |
| +3 days | 806 | −0.1162 | −3.32 | 0.0009 |
| **+5 days (release)** | 805 | **+0.0065** | +0.18 | **0.8549** |
| +7 days | 805 | +0.0191 | +0.54 | 0.5885 |

A strong apparent edge at the period date **vanishes entirely at
publication**. The retraction was correct and the platform's own alignment —
"forward returns measured from first tradable close on/after each report
week" — is right.

## Wrong — retracted

All four errors are the **same finding**, the one already corrected.

| Claim | Reported | Recomputed |
|---|---|---|
| `\|surprise_z\| → \|1w return\|` | IC +0.1007, t +2.85, p 0.004 | Spearman **+0.0639, t +1.81, p 0.070** |
| Split halves | +0.0847 / +0.1284 | **+0.0578 / +0.0783**, neither significant |
| Excluding 2020 and 2026 | "holds, +0.0897, p 0.017" | **+0.0452, p 0.231 — fails** |
| Q4 quartile contrast | robust, p 0.022 | p 0.022 full sample, but **p 0.074 excluding crisis years**, Mann-Whitney 0.112, no regime significant |

**Cause:** the reported +0.1007 was the **Pearson** correlation (recomputed:
+0.0936, p 0.008) quoted as an "IC". Everywhere else in this platform, IC means
Spearman rank. The two diverge here because the relationship sits in the tails
of `|z|` rather than in the rank ordering — the quartile means are not even
monotonic (Q1 3.99% > Q2 3.30%).

**Why it mattered:** this finding was about to be used to condition the
forecast's interval width. It was not, and the interval is conditioned on
realized volatility instead, which survives every stress test this one fails.

## Open question surfaced by the re-verification — now resolved, with a correction

`backtest_report.json` set `drift_detected: true` for both
`inventory_surprise` and `price_momentum_5d` on a threshold-and-sign
heuristic that never tested whether the halves differed by more than noise.

**Correction to what was said when this was raised.** The claim was that the
flag "overstates what two noisy halves can establish". Tested properly with
Fisher's z on the difference of the two correlations:

| Series | 1st half | 2nd half | Fisher z | p | Verdict |
|---|---|---|---|---|---|
| `inventory_surprise` | +0.0524 | −0.0869 | +1.969 | **0.049** | change supported |
| `price_momentum_5d` | +0.0597 | −0.0725 | +1.868 | 0.062 | not supported |

So the criticism was **right for momentum and wrong for inventory**. Both
halves are individually insignificant in both series (inventory: p 0.295 and
p 0.082) and yet inventory's *difference* is borderline significant. Two weak
estimates of opposite sign can differ reliably — that is a different question
from whether either is individually reliable, and conflating them was the
error.

Fixed: `drift_detected` now follows `p < 0.05` on the difference. A sign flip
the test does not support is published as `ic_sign_changed` with its own
warning, so nothing is hidden — the old flag's purpose was to draw the eye and
that is preserved. Each half's own significance is reported separately.

## Scoreboard

**8 of 12 claims reproduce exactly. 4 were wrong, and all 4 are the single
finding already retracted.** No other reported number failed re-derivation.
