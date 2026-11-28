"""
Manual trade plan from the latest readout (never places orders).

    python src/cli/plan.py [--readout data/readout.json] [--fraction 0.25] [--json]
    python src/cli/oil.py plan show

Reads data/readout.json (run the readout or the morning brief first) and the
local journal (data/journal/journal.json) if it exists. Writes
data/trade_plan.md and data/trade_plan.json.
Exit codes: 0 = trade idea, 2 = NO TRADE, 1 = error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.strategy import journal as jr  # noqa: E402
from src.engines.strategy import trade_plan as tp  # noqa: E402

DATA = _REPO_ROOT / "data"


def journal_status(path: Path = jr.JOURNAL_PATH) -> dict[str, dict] | None:
    j = jr.load(path)
    if not j["accounts"]:
        return None
    return {k: jr.status(j, k) for k in j["accounts"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oil-plan")
    ap.add_argument("--readout", default=str(DATA / "readout.json"))
    ap.add_argument("--journal", default=str(jr.JOURNAL_PATH))
    ap.add_argument("--fraction", type=float, default=tp.DEFAULT_FRACTION,
                    choices=[0.25, 0.33, 0.5])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = json.loads(Path(a.readout).read_text())
        plan = tp.build_plan(r, journal_status(Path(a.journal)), fraction=a.fraction)
    except Exception as exc:  # noqa: BLE001
        print(f"plan failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    md = tp.to_markdown(plan)
    (DATA / "trade_plan.md").write_text(md)
    (DATA / "trade_plan.json").write_text(json.dumps(plan, indent=2, default=str))
    print(json.dumps(plan, indent=2, default=str) if a.json else md)
    return 2 if plan["decision"] == "NO TRADE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
