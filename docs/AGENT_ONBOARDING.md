# Agent Onboarding — Oil Intelligence Platform

For an AI agent (Grok, Claude, Cursor, or any terminal-capable agent) being
pointed at this repository for the first time. Read `CLAUDE.md` for the
architectural contract; this file is how you stand the platform up and
operate it.

**Access level this guide assumes: read + trigger pipeline runs.** You may
refresh data and run engines. You may not place trades — no engine in this
repo touches a broker, and none should be added without the owner saying so.

---

## 1. Setup

```bash
git clone https://github.com/BellwetherHoldings/Kippa-oil-.git
cd Kippa-oil-
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then fill in .env — see §2
```

Note the **trailing hyphen** in the repo name. Without it you get a 404.

The repo is private. Cloning needs a GitHub credential with read access to
`BellwetherHoldings/Kippa-oil-`.

## 2. Keys

Fill in `.env` at the repo root. `.env.example` lists every variable with a
signup link. Only one is mandatory:

| Variable | Required? | Without it |
|---|---|---|
| `EIA_API_KEY` | **Yes** | `oil data pull` hard-fails; no inventory data |
| `FRED_API_KEY` | No | Macro engine falls back to the keyless public CSV endpoint |
| `DISCORD_WEBHOOK_URL` | No | Notifications silently no-op; all engines still run |
| `PLATFORM_API_KEYS` | Only for `oil api serve` | HTTP API returns 503 |

**Never commit `.env`.** It is gitignored three ways (`.env`, `.env.*`,
`*.env`). The single tracked exception is `.env.example`, which holds names
only. Before any push:

```bash
python src/cli/oil.py security audit    # exit 1 on findings
```

That scans every tracked file for credential shapes. Treat a non-zero exit
as a hard stop, not a warning.

## 3. Running it

Everything goes through one entry point: `python src/cli/oil.py <module> <command>`.
Run with no arguments for the full command list. The ones that matter:

**Read — cheap, no network, reads already-published artifacts:**

```bash
python src/cli/oil.py system status      # last full-system board
python src/cli/oil.py signal show        # composite from existing data
python src/cli/oil.py strategy show      # positioning recommendation
python src/cli/oil.py geo status         # per-event geopolitical breakdown
python src/cli/oil.py supply status      # four-metric supply stress table
python src/cli/oil.py confidence show    # confidence grade of latest composite
python src/cli/oil.py pnl show           # track record, marked to market
python src/cli/oil.py monitor status     # health, freshness, alerts
```

**Trigger — hits external APIs, consumes quota:**

```bash
python src/cli/oil.py data pull          # refresh EIA inventories + WTI
python src/cli/oil.py signal run         # data → engines → composite → strategy
python src/cli/oil.py system run full    # every engine, re-pulling data first
```

`system run full` is the expensive one. It calls EIA, FRED, CFTC and the
price feed. **Do not put it in a tight loop.** EIA's free tier is rate
limited, and burning it blinds the inventory signal — which carries the
single largest effective weight in the composite (~31%). Once or twice a
day is the intended cadence; the owner's scheduled jobs already cover it
when they are enabled.

**Continuous mode** (`oil watch run <mins>`) posts to Discord every N
minutes. It is market-aware and self-silences when CL is closed. Do not
start it without asking — the owner controls that loop deliberately, and
two copies running will double-post.

## 4. Where output lands

Engines publish JSON artifacts to `data/<engine_name>.json` following the
lifecycle in `docs/005_Engine_Architecture.md` (Receive → Validate →
Execute → Verify → Log → Publish).

**`data/*.json` is gitignored** — artifacts are local build output, not
source. A fresh clone has none of them, and every read command will report
`NOT_PUBLISHED` until you run the pipeline once. That is expected, not a bug.

What *is* tracked and readable without running anything:

- **`data/signal_log.jsonl`** — one line per cycle, schema 2. The richest
  single source: composite, label, WTI, and a per-component breakdown with
  `signal`, `confidence`, `weight`, `effective_weight`, and `staleness_days`.
  If you only read one thing, read the last line of this.
- **`data/trades.json`** — the trade ledger behind `pnl show`.
- **`reports/`** — 51 committed markdown reports (daily, macro, EIA weekly),
  catalogued in `reports/INDEX.md`.

## 5. HTTP API (optional)

If you need network rather than filesystem access, `src/api/app.py` serves
every published artifact read-only:

```bash
python src/cli/oil.py api serve          # 127.0.0.1:8000
curl -H "X-API-Key: $KEY" localhost:8000/api/v1/signal
curl localhost:8000/api/v1/resources     # list all 26 resources
```

Auth is `X-API-Key` against `PLATFORM_API_KEYS`, 60 req/min per key, every
call audited to `logs/api_audit.jsonl` with a hashed fingerprint — never the
key itself. Keys are readonly by default; append `:admin` to reach the
admin-only resources (`monitoring`, `observability`, `automation`,
`security`, `deployment`).

It binds **localhost only**. It is not hardened for public exposure: no
TLS, no key rotation, in-memory rate limiting that resets on restart. If you
need it reachable from outside the machine, that is a deployment task to
raise with the owner, not something to expose by changing the bind address.

## 6. Rules that are not negotiable

These come from the owner directly and from `docs/001_Project_Vision.md`.

1. **Never commit keys.** Run `security audit` before every push.
2. **State disagreements honestly.** When two measures conflict (vessel
   counts vs volume estimates is the recurring one), say so. When part of a
   score move comes from changed *confidence* rather than changed *facts*,
   say that explicitly. Never smooth over a contradiction to make a cleaner
   story — this is the owner's standing instruction, verbatim.
3. **Every output needs its evidence.** Artifacts carry `evidence` and
   `warnings` arrays. Read them. The warnings are usually where the real
   story is.
4. **Scores are not truth.** They are weighted, damped, confidence-adjusted
   estimates with known defects (§7).
5. **Don't fabricate a number.** If an engine hasn't published, say it
   hasn't published.

## 7. Known defects — do not trust these numbers blindly

> **Status update (2026-11-28, local working copy):** #1 is fixed. The
> inventory signal is now `-tanh(z/3)` and no longer saturates
> (`src/engines/scoring/composite_signal.py`). The geopolitical `as_of` is
> now the newest event `last_update`, not the run date. Sizing now defaults
> to `src/engines/strategy/prop_sizing.py`; Lucid is kept but is no longer
> the default. The readout command is documented in `docs/AGENT_USAGE.md`.
> Defects #2–#5 below are still open.

Logged by the owner and still open. An agent reading the composite should
know what is wrong with it:

1. **Inventory signal saturates.** `composite_signal.py:188` divides the
   surprise z-score by 3.0 and clips, so anything at |z| ≥ 3.0 saturates —
   a genuinely extreme inventory print reads the same as a merely large one. A `tanh` fix would rewrite every historical composite,
   which is why it is unfixed.
2. **Strategy sizing is discontinuous** at confidence-tier boundaries — a
   tiny confidence change can step position size.
3. **`inventory_surprise` is US-only** and carries the largest effective
   weight (~31% in recent cycles). The composite cannot see a global draw.
4. **No registry field for instrument confirmation.** The event registry
   records when an event was last *updated*, not when a dated external
   instrument was last confirmed still in force. This gap has already
   produced one published correction.
5. **Unreconciled supply balance** — 100th-percentile refinery runs plus
   collapsed imports plus an inventory build do not add up. Open for weeks.

Alongside those, the engine flags its own staleness. Recent cycles show
components 8–13 days old with `chokepoint_capacity` confidence down at
0.24. **Check `staleness_days` and `confidence` per component before
quoting a composite.** A high-conviction-looking number built on 13-day-old
chokepoint data is not high conviction.

## 8. Current state (as of the last commit on `claude/22-doc-build-9oucx2`)

- Last captured cycle: `2026-09-02T00:46Z`, composite **+0.242** (bullish),
  WTI 87.06.
- **Scheduled jobs are intentionally disabled.** Two watch keepalives and
  three report jobs (daily morning, Monday macro, EIA weekly) are all off —
  the owner paused them. Do not re-enable them or restart the watch loop
  without being asked.
- **There is a known gap in the price log**: no captures for Monday
  2026-08-31 (roughly 37 hours, Sun 22:46Z → Tue 11:46Z). The composite's
  shift from `neutral` to `bullish` straddles that gap, so the transition
  path is unobserved. Do not describe that regime change as if it were
  continuously measured.
