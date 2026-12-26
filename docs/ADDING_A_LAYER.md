# Adding a data layer to the Kippa terminal

A layer is **one file** in `src/api/layers/`. Drop it in, restart the
terminal, and it appears in the Layers menu. You never edit the main
screen.

---

## The shortest layer that works

Save as `src/api/layers/my_layer.py`:

```python
from .base import Layer, LayerResult

class MyLayer(Layer):
    name = "Something useful"              # plain words, shown on screen
    source = "where the numbers came from" # a human must be able to check
    refresh_minutes = 1440                 # how often it is worth refetching
    render = "panel"                       # panel | price_line | price_markers
    help_text = "One sentence: what this means, in plain words."

    def load(self) -> LayerResult:
        return LayerResult(
            as_of="2026-12-18",            # REQUIRED — the date of the data
            points=[{"date": "2026-12-18", "value": 42}],
            summary="One line the user reads first.",
            units="barrels",
        )
```

That is the whole contract. Restart the terminal and it is there.

---

## The five things every layer declares

| Field | What it is |
|---|---|
| `name` | What it is called on screen. Plain words, no jargon. |
| `source` | Where the numbers came from, named so a human can go check. |
| `refresh_minutes` | How often it is worth refetching. |
| `render` | How it draws — see below. |
| `help_text` | One sentence behind the **?** button. |

Optional: `stale_after_days` (default 45) and `enabled_by_default`.

## How it draws

- **`panel`** — its own card in the Data layers grid.
- **`price_markers`** — dashed vertical lines on the price chart. Each
  point needs a `date` matching a trading day (`YYYY-MM-DD`).
- **`price_line`** — a line over the price chart.

## Returning data

`LayerResult` fields: `as_of` (required), `points`, `summary`, `units`,
`health`, `message`, `extra`.

Put anything the reader should be warned about in `extra["caveat"]` — the
panel renders it under the heading **Limits**.

---

## The rules that are not negotiable

These are enforced by `base.py` and by `tests/test_terminal.py`.

1. **Always return `as_of`.** A result without a date is marked failed and
   not displayed. No date, no number.
2. **Never fill a gap with a guess.** If a month is missing from the
   source, leave it out. Do not interpolate, do not carry the last value
   forward, do not write a zero. A zero means *measured as zero* — on the
   Gulf imports layer, zero is the month cargoes actually stopped, and that
   fact would be destroyed by zero-filling.
3. **Fail loudly on yourself, quietly for everyone else.** Raise if you
   must — `safe_load()` catches it and marks only your layer broken. The
   rest of the screen keeps working.
4. **Cache if you call the network**, and say when you are serving the
   cache: set `extra["served_from"] = "cache"`. See `gulf_imports.py`.
5. **Never read a secret into the payload.** Keys come from `.env` via
   `os.getenv`. They must not appear in `points`, `summary` or `extra` —
   there is a test asserting this.
6. **Plain words.** `help_text` is for someone who does not trade for a
   living. Write "cargoes stopped", not "throughput nulled".

---

## The two worked examples

**`eia_report_days.py`** — the simple one. Reads a CSV we already have,
no network, no key, draws markers on the price chart. Start here.

**`gulf_imports.py`** — the full one. Fetches from the EIA API, paginates,
caches to `data/gulf_imports.csv`, falls back to that cache when the feed
is down, compares against a baseline, and states its own limits. Copy this
when your layer needs the network.

One thing `gulf_imports.py` shows that is worth stealing: it compares
against the **2025** average, not a ten-year average. US Gulf imports fell
from ~54,000 to ~15,000 thousand barrels a month between 2016 and 2025 as
shale displaced them. Against a ten-year mean, today reads −47% and looks
like a crisis. Against 2025, it reads +2% and is normal. **Pick the
baseline that answers the question you are actually asking, and say in
`help_text` which one you picked.**

---

## Checking your layer

```bash
python -c "
import sys; sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from src.api.layers import discover, import_errors
for l in discover():
    r = l.safe_load()
    print(f'[{r.health}] {l.name}: as_of={r.as_of} points={len(r.points)}')
    print('   ', r.summary, r.message)
print('import errors:', import_errors)
"
```

Then run the suite — it checks the contract for every layer you add:

```bash
python -m pytest tests/test_terminal.py -q
```

A file that fails to import is reported in the Layers menu as a broken
layer rather than taking the terminal down. Check there if yours does not
appear.
