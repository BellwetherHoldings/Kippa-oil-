# Agent usage — the oil readout

This page covers one command. It is the only thing an assistant needs to run.
Every other command in this repo is for the owner to run.

## Command

```bash
python src/cli/readout.py            # refresh what is reachable, then report
python src/cli/readout.py --no-refresh   # report from existing artifacts only
python src/cli/readout.py --json     # print the JSON instead of markdown
python src/cli/readout.py --capture  # also append the cycle to data/signal_log.jsonl
python src/cli/oil.py readout run    # same as the first line
```

- Runs headless with no prompts.
- Needs only Python and `requirements.txt`.
- An EIA key is optional. Without one, EIA data comes from EIA's public history spreadsheets.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every input is within 10 days. |
| 2 | Stale. The header reads `STALE — CONTEXT ONLY` and the direction gate is suppressed. |
| 1 | The readout itself failed. |

## Outputs

- Markdown: `data/readout.md`, printed to stdout (both gitignored).
- JSON: `data/readout.json`.

The sections always appear in this order:

1. **Freshness.** A header, plus a table of every composite component's `as_of` and age in days, plus the age of the newest `data/signal_log.jsonl` row. The readout is stale if any of these is more than 10 days old, a component is missing, or the composite is degraded.
2. **Composite and direction gate.** The gate is long, flat or short at |0.20|. When stale it reads `CONTEXT ONLY`, and the composite is shown for context only.
3. **WTI context.**
   - CL=F front month, from Yahoo: delayed, continuous front month.
   - EIA RWTC Cushing spot.
   - The latest US commercial crude stocks and their seasonal surprise.
4. **MCL sizing.** ETF Diamond Hands 100K, Phidias Premium 100K and ETF DTF 100K at 25 / 33 / 50% of the drawdown buffer. The engine is `src/engines/strategy/prop_sizing.py` and the rules are in `config/prop_rules.json`.
5. **Next EIA dates.** WPSR and STEO, read from eia.gov schedule pages. If a page can't be read, the date shows as `unknown`.

## Rules

- Quote the header and the freshness table before any number from this readout.
- When the header is `STALE — CONTEXT ONLY`, do not present the composite or gate as a trade signal.
- Contract counts come only from the sizing section. The composite, the strategy engine's suggested size and Lucid sizing never set a count.
- A sizing count of 0 means untradeable at that fraction. Do not shrink the stop to make it fit.
- The inventory surprise is measured against the prior 5-year same-week average. It is not an analyst consensus.
- Report a failed refresh step as failed. Do not fill the gap with an estimate.
- Never print the contents of `.env` or any key.
- Prop rules are dated external facts. Re-verify them on the firm pages before funding.
