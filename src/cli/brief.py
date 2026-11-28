"""
Morning brief — ONE command: readout + manual trade plan + journal status.

    python src/cli/brief.py [--no-refresh] [--capture] [--fraction 0.25]
    python src/cli/oil.py brief run

1. Runs the readout (refreshing every reachable input unless --no-refresh)
   and writes data/readout.md/.json exactly as `readout run` does.
2. Builds the trade plan (src/engines/strategy/trade_plan.py) from it.
3. Adds journal status per account (local data/journal/journal.json).
Writes data/brief.md and data/brief.json.
Exit codes: 0 = fresh + trade idea; 2 = stale or NO TRADE; 1 = error.
Kippa never places orders; the plan is a checklist for manual execution.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.cli import journal as jcli  # noqa: E402
from src.cli import plan as pcli  # noqa: E402
from src.cli import readout  # noqa: E402
from src.engines.strategy import trade_plan as tp  # noqa: E402

DATA = _REPO_ROOT / "data"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oil-brief")
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--capture", action="store_true")
    ap.add_argument("--diff-previous", action="store_true")
    ap.add_argument("--fraction", type=float, default=tp.DEFAULT_FRACTION, choices=[0.25, 0.33, 0.5])
    ap.add_argument("--out-md", default=str(DATA / "brief.md"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = readout.build(do_refresh=not a.no_refresh, capture=a.capture, diff=a.diff_previous)
    except Exception as exc:  # noqa: BLE001
        print(f"brief failed in readout: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    rmd = readout.to_markdown(r)
    (DATA / "readout.md").write_text(rmd)
    (DATA / "readout.json").write_text(json.dumps(r, indent=2, default=str))
    js = pcli.journal_status()
    plan = tp.build_plan(json.loads(json.dumps(r, default=str)), js, fraction=a.fraction)
    pmd = tp.to_markdown(plan)
    (DATA / "trade_plan.md").write_text(pmd)
    (DATA / "trade_plan.json").write_text(json.dumps(plan, indent=2, default=str))
    if js:
        jmd = "\n\n".join(jcli._fmt_status(s) for s in js.values())
    else:
        jmd = ("No journal yet. Start one with `python src/cli/journal.py init ETF_DH_100K "
               "--phase evaluation` (sizing above assumes a fresh account).")
    md = (f"# Kippa morning brief — {r['generated_local']} (America/Chicago)\n\n"
          f"**{r['header']}** · Plan: **{plan['decision']}**\n\n"
          f"---\n\n{pmd}\n---\n\n# Journal\n\n{jmd}\n\n---\n\n{rmd}")
    Path(a.out_md).write_text(md)
    (DATA / "brief.json").write_text(json.dumps({"readout": r, "plan": plan, "journal": js},
                                                indent=2, default=str))
    print(json.dumps({"plan": plan, "journal": js}, indent=2, default=str) if a.json else md)
    if r["exit_code"] != readout.EXIT_FRESH or plan["decision"] == "NO TRADE":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
