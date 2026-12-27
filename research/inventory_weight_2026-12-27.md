# What the evidence says about the inventory_surprise weight

**Date:** 2026-12-27 · asked for: numbers to decide on

`inventory_surprise` carries 26% nominal and **32.5% effective** weight — the
heaviest input to the composite. The backtest says *"no 1-week predictive
power in this sample — consider reducing its composite weight."* Three
findings, in order of how much they matter.

## 1. The 26% was set on a lookahead-contaminated number

`config/weights.json` v3 records the evidence it was set on:

> inventory_surprise: Spearman IC **+0.131** at 1w — predictive in both sample
> halves (**+0.203 / +0.061**)

Re-measured on the same data, with the signal convention the composite uses:

| Entry point | n | IC | 1st half | 2nd half |
|---|---|---|---|---|
| EIA `period` date — **lookahead** | 806 | **+0.1268** | **+0.1972** | **+0.0612** |
| publication, `period + 6d` — correct | 805 | −0.0268 | +0.0392 | −0.0847 |

The lookahead row reproduces the stored evidence to three decimal places on
the second half (+0.061 vs +0.0612). **The weight's stated justification is an
artifact of entering before the data was public.** This is the same defect that
produced an apparent edge of −0.13 collapsing to +0.007 when re-aligned.

That does not make 26% the wrong number. It makes it an **unjustified** one.

## 2. Changing it changes nothing today

Freed weight redistributed proportionally across the other six:

| inventory weight | composite | label |
|---|---|---|
| 26% (current) | −0.1259 | neutral |
| 20% | −0.1195 | neutral |
| 13% (half) | −0.1117 | neutral |
| 5% | −0.1022 | neutral |
| 0% | −0.0960 | neutral |

The label is **neutral at every weight**. On today's inputs the choice changes
no decision at all.

## 3. No weight is supported by the evidence — including zero

Two-component sub-composite (inventory + momentum), publication-aligned,
n=802. These are the only components with usable history; geopolitical,
supply chain, sentiment, macro and chokepoint capacity have **21 days or
fewer** and cannot be weighted on evidence at all.

| inventory share | momentum share | IC | t | p |
|---|---|---|---|---|
| 100% | 0% | −0.0215 | −0.61 | 0.54 |
| 76% | 24% | −0.0289 | −0.82 | 0.41 |
| 50% | 50% | −0.0226 | −0.64 | 0.52 |
| 0% | 100% | −0.0115 | −0.32 | 0.75 |

SE(IC) at n=802 is 0.0353, so |IC| must exceed **0.0707** for t=2. The largest
|IC| across every split is **0.0289**. None is distinguishable from zero.

And the splits are not distinguishable from **each other**: 100% inventory
against a 50/50 split is Fisher z **+0.02, p 0.984**.

**You cannot optimise a weight when every candidate produces an information
coefficient indistinguishable from zero.** Detecting a real difference between
these splits would need decades of weekly data — the same power wall the
platform already documented (IC 0.03 needs ~85 years).

## What this adds up to

- **Reducing the weight cannot be shown to improve the signal.** Nothing here
  supports 13% over 26% on performance grounds.
- **Keeping 26% on its stated rationale is indefensible**, because that
  rationale is a lookahead artifact.
- Those are different problems. The first has no answer available. The second
  has an obvious one: correct the record.

## Done, and not done

**Done:** the evidence block in `config/weights.json` has been corrected to
state the publication-aligned figures and to record that v3 was set on a
contaminated number. A false provenance record is a defect regardless of what
the weight should be.

**Not done:** the weights themselves are unchanged. Changing them is a
judgement about an unmeasurable quantity, and doc 001 invariant 8 puts that
with the owner, not with this engine or with me.
