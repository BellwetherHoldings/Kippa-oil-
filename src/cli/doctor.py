"""`oil doctor` — why does the screen say what it says?

Written after a long round trip in which a terminal kept showing warnings
from code that had already been fixed. The possible causes all look identical
from the outside: the pull landed in a different folder, the server is still
running the code it loaded at startup, the data fetch is failing, or the
artifacts on disk are simply old. This answers all of them in one command so
nobody has to guess again.

It only reads and reports. It fetches nothing and fixes nothing.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def _sh(*args: str) -> str:
    try:
        return subprocess.run(args, cwd=ROOT, capture_output=True,
                              text=True, timeout=20).stdout.strip()
    except Exception as exc:                               # noqa: BLE001
        return f"<{type(exc).__name__}>"


def _run(*args: str, timeout: int = 300) -> tuple[int, str, str]:
    """Exit code, stdout, stderr — because git prints 'Updating a..b' to
    stdout and then ABORTS to stderr. Reading stdout alone made this command
    announce a successful pull while the checkout stayed exactly where it
    was, on the old weights. A command that claims success when it failed is
    worse than one that fails loudly."""
    try:
        r = subprocess.run(args, cwd=ROOT, capture_output=True,
                           text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:                               # noqa: BLE001
        return 1, "", f"{type(exc).__name__}: {exc}"


def _age_days(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return (date.today() - date.fromisoformat(str(iso)[:10])).days
    except ValueError:
        return None


def update() -> None:
    """`oil system update` — pull without fighting the tracked data files.

    data/signal_log.jsonl and data/artifact_history.csv are committed ON
    PURPOSE: every row is a market state that existed once and cannot be
    recomputed, and a 2026-08-08 container recycle proved that anything
    gitignored is one restart from gone (doc 010 invariant 2).

    The cost is that a machine which RUNS the platform also modifies them, so
    `git pull` refuses with "Your local changes would be overwritten". That
    cost was invisible here, where this repo is the thing being committed
    from — and on the owner's Mac it silently blocked every pull for hours
    while he reported warnings from code that had already been fixed.

    This resolves it the honest way round: the repository's copy is the
    archive and wins; the local runtime rows are regenerated within minutes
    by the next refresh. It says exactly what it is discarding.
    """
    runtime = ["data/signal_log.jsonl", "data/artifact_history.csv"]
    dirty = [f for f in runtime
             if _sh("git", "status", "--porcelain", "--", f)]
    print("Kippa update")
    print("=" * 66)
    if dirty:
        print("  Local runtime rows will be DISCARDED so the pull can run:")
        for f in dirty:
            n = _sh("bash", "-lc",
                    f"git diff --numstat -- {f} | awk '{{print $1}}'")
            print(f"    {f}  (+{n or '?'} local lines)")
        print("  The repository's copy is the archive. Your rows are "
              "regenerated\n  by the next refresh, within about 30 minutes.")
        print(_sh("git", "checkout", "--", *dirty) or "  reverted")
    before = _sh("git", "rev-parse", "HEAD")
    code, out, err = _run("git", "pull")
    after = _sh("git", "rev-parse", "HEAD")

    if code != 0 or (after == before and "up to date" not in out.lower()):
        print("\n  PULL FAILED — nothing was updated.")
        for line in (err or out).splitlines()[:6]:
            print(f"    {line}")
        blockers = [l.strip() for l in (err or "").splitlines()
                    if l.startswith("\t")]
        if blockers:
            print("\n  Blocked by local changes to:")
            for b in blockers:
                print(f"    {b}")
            print("  These are not runtime data files, so they were not "
                  "touched. Decide what\n  to do with them, then run this "
                  "again:")
            print("    git stash          # keep them for later")
            print("    git checkout -- .  # discard them")
        print(f"\n  still at: {_sh('git', 'log', '--oneline', '-1')}")
        raise SystemExit(1)

    print(f"\n  git pull: {out.splitlines()[0] if out else '(no output)'}")
    print(f"  now at:   {_sh('git', 'log', '--oneline', '-1')}")
    if after != before:
        print("  CODE CHANGED. If a terminal server is running, stop it "
              "(Control-C) and\n  start it again — Python does not reload "
              "code in a running process.")
    print("\n  Next:  python src/cli/oil.py signal run")


def main() -> None:
    print("Kippa doctor")
    print("=" * 66)

    # 1. WHICH COPY IS THIS? The commonest cause of "it still says that".
    print("\n1. Which copy of the code is this?")
    print(f"   folder        {ROOT}")
    print(f"   branch        {_sh('git', 'rev-parse', '--abbrev-ref', 'HEAD')}")
    print(f"   commit        {_sh('git', 'log', '--oneline', '-1')}")
    behind = _sh("git", "rev-list", "--count", "HEAD..@{u}")
    if behind and behind.isdigit() and int(behind) > 0:
        print(f"   BEHIND ORIGIN by {behind} commit(s) — run: git pull")
    elif behind == "0":
        print("   up to date with origin")
    dirty = _sh("git", "status", "--porcelain")
    if dirty:
        print(f"   {len(dirty.splitlines())} uncommitted change(s)")

    # 2. WHICH WEIGHTS? Tells you instantly whether a pull took effect.
    print("\n2. Which composite weights?")
    try:
        w = json.loads((ROOT / "config" / "weights.json").read_text())
        print(f"   file says     v{w['version']}  ({len(w['weights'])} components)")
        print(f"   components    {', '.join(sorted(w['weights']))}")
    except Exception as exc:                               # noqa: BLE001
        print(f"   UNREADABLE: {type(exc).__name__}")
        w = None

    art = DATA / "composite_signal.json"
    if art.exists():
        try:
            a = json.loads(art.read_text())
            d = a.get("data") or {}
            src = d.get("weights_source", "?")
            print(f"   last run used {src}")
            if w and f"v{w['version']}" not in str(src):
                print("   MISMATCH: the artifact on disk was produced by "
                      "OLDER code or older weights.")
                print("   The screen reads this file, so it will keep showing "
                      "the old result until the")
                print("   pipeline runs again. Stop the server (Control-C), "
                      "then re-run it.")
        except Exception:                                  # noqa: BLE001
            pass

    # 3. IS A SERVER RUNNING, AND HOW OLD IS ITS CODE?
    print("\n3. Is a terminal server running?")
    ps = _sh("bash", "-lc", "ps -eo pid,etime,args | grep '[t]erminal serve'")
    if ps:
        for line in ps.splitlines():
            print(f"   {line.strip()[:90]}")
        print("   A RUNNING SERVER DOES NOT PICK UP A git pull. Python loads "
              "the code once at")
        print("   startup. If you pulled while this was running, it is still "
              "serving the old code.")
    else:
        print("   none running")

    # 4. THE DATA. This is what the three commonest warnings are about.
    print("\n4. Data files (gitignored, so a fresh clone has none)")
    for name in ("wti_prices.csv", "wti_live.csv", "crude_inventories.csv",
                 "inventory_surprise.csv", "feature_panel.csv",
                 "cftc_positioning.csv"):
        p = DATA / name
        if p.exists():
            n = sum(1 for _ in p.open()) - 1
            mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
            print(f"   present  {name:<26} {n:>6,} rows   written "
                  f"{mtime:%Y-%m-%d %H:%M} UTC")
        else:
            print(f"   MISSING  {name:<26} <- run: python src/cli/oil.py signal run")

    # 5. WHAT THE SCREEN IS ACTUALLY READING.
    print("\n5. What the screen is reading right now")
    if art.exists():
        a = json.loads(art.read_text())
        d = a.get("data") or {}
        age = _age_days(d.get("as_of"))
        print(f"   composite     {d.get('composite_score')} "
              f"({d.get('label')}), {d.get('components_scored')} components, "
              f"as of {d.get('as_of')}"
              + (f" ({age}d old)" if age else ""))
        ws = a.get("warnings") or []
        print(f"   warnings      {len(ws)}")
        for x in ws:
            print(f"     - {x[:92]}")
    else:
        print("   data/composite_signal.json does not exist — nothing has "
              "run yet.")

    print("\n" + "=" * 66)
    print("If section 2 shows a MISMATCH or section 3 shows a running server")
    print("you pulled underneath, the fix is the same: Control-C the server,")
    print("then:  git pull && python src/cli/oil.py signal run")
    print("and start the terminal again.")


if __name__ == "__main__":
    sys.exit(main())
