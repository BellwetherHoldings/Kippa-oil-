# Agent usage — the morning brief and the oil readout

Kippa is **decision support for manual trading**. Nothing in this repo places,
modifies or cancels orders, and nothing should be added that does (ETF ToS (ac)
bans AI/bots/automation without written authorization; (x) bans third-party
execution; Phidias bans automated trading).

## Morning brief (one command)

```bash
python src/cli/brief.py                  # refresh, readout, trade plan, journal status
python src/cli/brief.py --no-refresh     # from existing artifacts only
python src/cli/brief.py --capture --diff-previous   # weekly run
python src/cli/oil.py brief run          # same as the first line
```

Writes `data/brief.md` / `data/brief.json`, plus `data/readout.*` and
`data/trade_plan.*` (all gitignored). Exit 0 = fresh with a trade idea;
2 = stale or NO TRADE; 1 = error.

The plan (`src/engines/strategy/trade_plan.py`) says **NO TRADE** with the
reason when the readout is stale, the composite is inside the ±0.20 gate, ATR or
price is missing, or every account sizes to 0. Otherwise it gives a direction
IDEA: entry reference, a 2×ATR14 stop (never shrunk), contracts per account from
`prop_sizing.stop_aware_contracts` using the journal's remaining drawdown room
and today's DLL headroom, invalidation, a 5-session time stop, the next 7 days of
sourced events with Kippa's blackout policy (`config/event_calendar.json`), and
the prop activity requirements (`config/prop_requirements.json`). Every plan
quotes the edge-test verdict (`research/2026-11-28_edge_test.md`: no
demonstrated out-of-sample edge).

`python src/cli/plan.py` rebuilds only the plan from `data/readout.json`.

Owner policy lives in `config/plan_policy.json`. With the shipped default
`use_kippa_direction_for_entries: false`, a fresh non-neutral composite is shown
as context and the plan still says NO TRADE (systematic). Only Jakob changes it.

Research commands (no trading output): `python src/cli/oil.py backtest edge`
(Kippa gate edge test) and `python src/cli/oil.py backtest candidates`
(candidate sweep; results in `research/2026-11-29_candidate_sweep.*`).

## Trade journal (local, manual trades only)

```bash
python src/cli/journal.py init ETF_DH_100K --phase evaluation --start-date 2026-11-30
python src/cli/journal.py add ETF_DH_100K long 1 83.10 2026-11-30T09:45 --stop 75.10 --fees 3.88
python src/cli/journal.py close 1 84.20 2026-12-01T13:05
python src/cli/journal.py mark ETF_DH_100K 82.40      # mark open trades
python src/cli/journal.py status                      # exit 3 on any RISK/BREACH flag
python src/cli/journal.py list
python src/cli/journal.py export trades.csv
```

Stored in `data/journal/journal.json` (gitignored). Times without an offset are
America/Chicago; the trading day follows the CME session (18:00 ET starts the
next day; Sunday evening = Monday). Status tracks realized/open P&L, the
trailing (EOD) or static floor and its $100,100 lock, DLL headroom from the prior
session's close, the ETF weekly-trade rule, ATDs, Phidias consistency, target or
safety-net progress, and flags risk BEFORE a breach (open risk to stops vs DLL
headroom / room to floor; open trades without a stop).

## The oil readout

The readout is the data layer the brief runs first.

## Command

```bash
python src/cli/readout.py            # refresh what is reachable, then report
python src/cli/readout.py --no-refresh   # report from existing artifacts only
python src/cli/readout.py --json     # print the JSON instead of markdown
python src/cli/readout.py --capture  # also append the cycle to data/signal_log.jsonl
python src/cli/readout.py --diff-previous           # add section 6: changes since the last signal_log row
python src/cli/readout.py --capture --diff-previous # weekly run: diff against last week, then log this week
python src/cli/oil.py readout run    # same as the first line
```

- Runs headless with no prompts.
- Needs only Python and `requirements.txt`.
- An EIA key is optional. If `EIA_API_KEY` is set, the keyed EIA v2 API is used. If it is absent or the keyed call fails, EIA data comes from EIA's public history spreadsheets. The path used is recorded in `data/eia_source.json`; the key itself is never written.
- CFTC positioning (WTI, NYMEX code 067651) needs no key: the CFTC Socrata API first, then the CFTC annual legacy files (`deacotYYYY.zip`) as a fallback.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every input is within 10 days. |
| 2 | Stale. The header reads `STALE — CONTEXT ONLY` and the direction gate is suppressed. |
| 1 | The readout itself failed. `data/readout.json` (or `--out-json`) still gets `{schema_version, status: "error", exit_code: 1, error, generated_local}`. |

## JSON contract (`schema_version` 2)

These top-level keys are stable:

| Key | Contents |
|---|---|
| `schema_version` | Integer. Bumped on any breaking change. |
| `status` | `fresh`, `stale` or `error`. |
| `exit_code` | 0, 2 or 1. Always equals the process exit code. |
| `header` | The header text. |
| `staleness` | Per-component freshness, plus the reasons it is stale. |
| `sourced_evidence` | The newest dated source in the geo registry, per chokepoint and per event. |
| `diff` | `null` unless `--diff-previous` is passed. |
| `composite` | The composite score and the direction gate. |
| `wti` | WTI context. |
| `sizing` | MCL sizing. |
| `calendar` | Next EIA dates. |
| `refresh` | Which refresh steps ran, and whether each one succeeded. |

How `diff` works:
- `diff` compares against the last `data/signal_log.jsonl` row. That row is read before `--capture` appends a new one.
- It reports the composite (from, to, delta), the label, the raw gate, WTI when both prices are known, and every component whose `signal`, `as_of`, `confidence` or `effective_weight` changed. Unchanged components are omitted.
- If there is no previous row, `diff.available` is `false` and `diff.reason` explains why.

## Outputs

- Markdown: `data/readout.md`, printed to stdout (both gitignored).
- JSON: `data/readout.json`.

The sections always appear in this order:

1. **Freshness.** This section has three parts:
   - A header, a table of every composite component's `as_of` and its age in days, and the age of the newest `data/signal_log.jsonl` row. The readout is stale if any of these is more than 10 days old, a component is missing, or the composite is degraded.
   - The newest dated source in the geo registry, plus a chokepoint table: latest observation, its age, capacity %, and whether it has dated `source_refs`.
   - An event table: last dated source, and when the severity was last assessed. Confirming an event's status with a source does NOT re-assess its severity. The severity date only moves when the owner re-scores it.
2. **Composite and direction gate.** The gate is long, flat or short at |0.20|. When stale it reads `CONTEXT ONLY`, and the composite is shown for context only.
3. **WTI context.**
   - CL=F front month, from Yahoo: delayed, continuous front month.
   - EIA RWTC Cushing spot.
   - The latest US commercial crude stocks and their seasonal surprise.
4. **MCL sizing.** ETF Diamond Hands 100K, Phidias Premium 100K and ETF DTF 100K at 25 / 33 / 50% of the drawdown buffer. The engine is `src/engines/strategy/prop_sizing.py` and the rules are in `config/prop_rules.json`.
5. **Next EIA dates.** WPSR and STEO, read from eia.gov schedule pages. If a page can't be read, the date shows as `unknown`.
6. **Changes since the previous signal_log row.** Shown only with `--diff-previous`.

## Rules

- Quote the header and the freshness table before any number from this readout.
- When the header is `STALE — CONTEXT ONLY`, do not present the composite or gate as a trade signal.
- Contract counts come only from the sizing section. The composite, the strategy engine's suggested size and Lucid sizing never set a count.
- A sizing count of 0 means untradeable at that fraction. Do not shrink the stop to make it fit.
- The inventory surprise is measured against the prior 5-year same-week average. It is not an analyst consensus.
- Report a failed refresh step as failed. Do not fill the gap with an estimate.
- Never print the contents of `.env` or any key.
- Geo registry entries written from 2026-11-28 must carry `source_refs`: url, published date, publisher and claim. Do not invent a severity or capacity. If something can't be sourced, leave it stale. See `research/2026-11-28_registry_refresh.md`.
- Prop rules are dated external facts. Re-verify them on the firm pages before funding.
- Prop facts in `config/prop_requirements.json` carry `status` verified/unverified; say which when quoting them.
- Never suggest a scratch trade to satisfy an activity rule (ETF says those do not count); point to the trading-break form instead.
- Event dates come only from the publisher's page (`config/event_calendar.json`) or the readout's live EIA reads. Unknown stays unknown.
- Geo scoring uses the evidence rubric (`src/intelligence/geopolitical/severity_rubric.py`, PR #5) when the registry says `"scoring": "rubric_v1"`.
