# Adding a domain view to the Kippa terminal

A **layer** decorates the price chart. A **view** is a place you can stand
and look at a whole domain — geo, supply chain, refineries, macro,
positioning. Both are one file, auto-discovered, and neither requires
touching the main screen.

Views live in `src/api/views/`. Drop a file in, restart, it is in the nav.

---

## The shortest view that works

Save as `src/api/views/freight.py`:

```python
from .base import Metric, View, ViewDetail

class Freight(View):
    title = "Freight"                      # the nav button
    subtitle = "Tanker rates"              # tooltip
    doc = "020"                            # governing document
    artifact = "supply_chain_stress"       # which published JSON it reads
    order = 70                             # nav position, lower sorts first
    help_text = "What it costs to move a barrel by sea, in plain words."

    def detail(self) -> ViewDetail:
        d = self.load_artifact()           # None if not published
        if not d:
            return ViewDetail(as_of=None, health="failed",
                              message="That artifact has not been published.")
        return ViewDetail(
            as_of=d["as_of"],              # REQUIRED
            headline=d["stress_score"],
            headline_label="freight stress, 0-100",
            level=d.get("stress_level", ""),
            summary="One plain sentence the reader sees first.",
            metrics=[Metric(label="Example rate", value=42, as_of=d["as_of"],
                            units="$/tonne",
                            context="What this number means, in plain words.")],
            notes=["Anything the reader must know before trusting it."],
        )
```

That is the whole contract.

---

## What a view returns

| Field | What it is |
|---|---|
| `as_of` | **Required.** The date of the data. No date, no display. |
| `headline` / `headline_label` | The one number someone came for. |
| `level` | Word form — `elevated`, `high`, `within range`. |
| `summary` | One plain sentence. |
| `metrics` | The rows. Each is a `Metric`. |
| `notes` | Caveats and contradictions. Loud ones get an amber box. |
| `markers` | `{date, label}` events for the price chart. |
| `series` | `{date, value}` if you genuinely have a history. |

A `Metric` carries `label`, `value`, `as_of`, `units`, `context` (plain
words), `tone` (`good`/`bad`/`warn`/`neutral`) and `extreme` (e.g. "100th
percentile of 3 years").

`tone` is never the only carrier of meaning — the page pairs every tone
with a symbol and a word, because colour alone fails for a colour-blind
reader and in print. A test enforces this.

---

## The rules that are not negotiable

Enforced by `base.py` and `tests/test_views.py`.

1. **Always return `as_of`.** A view without a date is marked failed and
   not drawn.
2. **`load_artifact()` returns `None` when a file is absent — keep it
   that way.** Do not substitute `{}` and render a confident zero for
   something nobody measured.
3. **Never recompute a score.** A view reads what an engine published and
   explains it. If a number is wrong, the engine is wrong; fix it there.
   A view that quietly corrects its input hides the defect.
4. **Never invent a series.** If only the latest reading is published, say
   so in a note and draw nothing. `positioning.py` does exactly this: the
   engine holds 156 weeks of CFTC history but publishes one, so the view
   states that plainly rather than drawing a line through a single point.
5. **Say what the data cannot do.** Positioning cannot see resting stop
   orders — no public feed carries them. The view says so, because a
   reader will otherwise assume it can.
6. **Fail loudly on yourself, quietly for everyone else.** Raise if you
   must; `safe_detail()` catches it and marks only your view broken.
7. **Plain words.** `help_text` and `context` are for someone who does not
   trade for a living. Write "refineries are running flat out", not
   "utilization at the 100th percentile".

---

## Worked examples to copy

- **`refineries.py`** — the simplest useful one. Pulls three rows out of a
  larger artifact, reads a CSV for context, and flags a measure pinned at
  the top of its range.
- **`positioning.py`** — the honest one. Shows what the data supports and
  states three separate limits: no published history, no visibility of
  stops, and a weekly publication lag.
- **`overall.py`** — the aggregator. Reads ten artifacts and keeps the
  no-edge backtest verdict beside the headline numbers on purpose.
- **`geopolitical.py`** — separates "could not measure" from "out of scope
  by design", so the alarm means something.

---

## Checking your view

```bash
python3 -c "
import sys; sys.path.insert(0,'.')
from src.api.views import discover, import_errors
for v in discover():
    d = v.safe_detail()
    print(f'[{d.health}] {v.title}: as_of={d.as_of} rows={len(d.metrics)}')
    for n in d.notes: print('    note:', n[:100])
print('import errors:', import_errors)
"
python3 -m pytest tests/test_views.py -q
```

A file that will not import is reported under `import_errors` and skipped —
the nav still works. Check there if yours does not appear.
