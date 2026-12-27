# Does the inventory-surprise approach work on anything but crude?

**Date:** 2026-12-27 · Roadmap item `multi-commodity`

The platform's own verdict on crude is "not predictive": a 1-week Spearman IC
of −0.022 on 802 weeks. Commodities became configuration today, so the
question became answerable for four of them with identical arithmetic — the
same `compute_surprise`, the same publication alignment.

## Method and pre-registration

`surprise_z → forward return`, Spearman, entry on the first tradable price on
or after `period + 6 days` (publication, not the week described). **8 tests
declared before running: 4 commodities × 2 horizons.** Bonferroni threshold at
α=0.05 is therefore **p < 0.0063**.

| Commodity | Horizon | n | IC | t | p | Verdict |
|---|---|---|---|---|---|---|
| crude | 1w | 2224 | +0.0264 | +1.25 | 0.213 | no |
| crude | 4w | 2221 | +0.0832 | +3.93 | 0.0001 | significant |
| natural gas | 1w | 805 | −0.0084 | −0.24 | 0.813 | no |
| natural gas | 4w | 802 | −0.0516 | −1.46 | 0.145 | no |
| distillate | 1w | 2224 | **−0.1272** | −6.05 | 1.7e−09 | significant |
| distillate | 4w | 2221 | −0.0574 | −2.71 | 0.0069 | nominal only |
| gasoline | 1w | 1845 | **−0.1786** | −7.79 | 1.1e−14 | significant |
| gasoline | 4w | 1842 | −0.1077 | −4.65 | 3.3e−06 | significant |

The sign is negative for products: a bigger-than-seasonal **build predicts
lower prices**. Economically sensible, and the opposite direction would have
been a warning sign.

## Three ways it was attacked, and it held

**1. Autocorrelation.** Retail fuel prices are sticky, which inflates
t-statistics. Lag-1 autocorrelation of the forward returns: crude −0.075,
natural gas −0.003, **distillate +0.488, gasoline +0.573**. Effective sample
sizes collapse from 2224→766 and 1845→501, inflating t by 1.70× and 1.92×.
Corrected: distillate t −3.55 (p 0.0004), gasoline t −4.05 (p 0.0001). Both
still clear Bonferroni.

**2. Is it just the wholesale→retail lag?** If inventories move crude, and
retail follows crude weeks later, the IC would be rediscovering a public move.
Residualising the retail return on the **prior week's** crude move (already
public at entry) barely touches it: distillate −0.1272 → −0.1255, gasoline
−0.1786 → −0.1756. The surprise is only weakly related to the prior crude move
(−0.024, −0.058).

**3. Does crude reconcile with the platform?** On the platform's own window
(2011+) crude 4w is +0.0226, p 0.52 — the same magnitude as its published
−0.021, the sign being the `−surprise_z` signal convention. No disagreement.

## The finding that matters, and its limit

**Product inventory surprises predict product prices. Crude inventory
surprises do not predict crude prices.** That is a clean, consistent result
across two independent products and it is the first thing resembling an edge
this platform has measured.

**But retail survey prices are not a tradable instrument.** Nobody can
transact in EIA's weekly national average pump price, and it is published with
its own lag. This is therefore a **fuel-cost forecasting result, not a trading
signal** — useful for anticipating diesel and gasoline costs, not for taking a
futures position. Calling it an edge without that sentence would be the
fourth fabricated signal of the session.

Testing it against **wholesale/futures** product prices (RBOB, ULSD) is the
obvious next step and would settle whether anything tradable is there. Those
series are not in EIA's free API.

## Incidental: crude's edge existed and died

| Window | n | IC (4w) | p |
|---|---|---|---|
| pre-2011 | 1419 | **+0.1210** | <0.0001 |
| 2011+ | 802 | +0.0226 | 0.52 |

Independent corroboration of the platform's own drift detection, from a
longer sample than the platform uses.

## What was NOT done

Nothing here is wired into the composite, confidence or sizing. Loading a
commodity is not validating it, and a retail-price relationship is not a
trade.
