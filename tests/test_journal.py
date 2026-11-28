"""Journal: P&L, session dates, prop-rule flags (no broker code anywhere)."""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.cli import journal as cli  # noqa: E402
from src.engines.strategy import journal as jr  # noqa: E402


def _j(acct="ETF_DH_100K", phase="evaluation"):
    j = {"accounts": {}, "trades": []}
    jr.init_account(j, acct, phase, 100_000.0, "2026-11-30")
    return j


def test_session_date_rolls_at_6pm_et_and_weekend():
    ny = ZoneInfo("America/New_York")
    assert jr.session_date(datetime(2026, 12, 1, 17, 59, tzinfo=ny)) == date(2026, 12, 1)
    assert jr.session_date(datetime(2026, 12, 1, 18, 0, tzinfo=ny)) == date(2026, 12, 2)
    # Sunday evening belongs to Monday
    assert jr.session_date(datetime(2026, 11, 29, 18, 5, tzinfo=ny)) == date(2026, 11, 30)
    # naive time = America/Chicago: 17:30 CT = 18:30 ET -> next session
    assert jr.session_date(jr.parse_time("2026-12-01T17:30")) == date(2026, 12, 2)


def test_pnl_long_short_and_fees():
    j = _j()
    t = jr.add_trade(j, "ETF_DH_100K", "long", 2, 80.0, "2026-11-30T09:00", stop=78.0,
                     exit=81.0, exit_time="2026-11-30T10:00", fees=3.88)
    assert jr.trade_pnl(t) == pytest.approx(200.0)
    s = jr.add_trade(j, "ETF_DH_100K", "short", 1, 80.0, "2026-11-30T11:00", stop=81.0,
                     exit=80.5, exit_time="2026-11-30T12:00", fees=1.94)
    assert jr.trade_pnl(s) == pytest.approx(-50.0)
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 1))
    assert st["realized_pnl"] == pytest.approx(200 - 3.88 - 50 - 1.94)


def test_validation_errors():
    j = _j()
    with pytest.raises(jr.JournalError):
        jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-11-30T09:00", stop=81.0)
    with pytest.raises(jr.JournalError):
        jr.add_trade(j, "NOPE", "long", 1, 80.0, "2026-11-30T09:00")
    with pytest.raises(jr.JournalError):
        jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-11-30T09:00", exit=81.0)
    t = jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-11-30T09:00")
    with pytest.raises(jr.JournalError):
        jr.close_trade(j, t["id"], 81.0, "2026-11-29T09:00")


def test_trailing_floor_uses_prior_eod_and_locks():
    j = _j()
    jr.add_trade(j, "ETF_DH_100K", "long", 10, 80.0, "2026-11-30T09:00",
                 exit=81.0, exit_time="2026-11-30T10:00")          # +1000
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 1))
    assert st["floor"] == pytest.approx(101_000 - 3500)
    jr.add_trade(j, "ETF_DH_100K", "long", 10, 80.0, "2026-12-01T09:00",
                 exit=84.0, exit_time="2026-12-01T10:00")          # +4000
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 2))
    assert st["floor"] == pytest.approx(100_100)                   # locked
    assert st["target"]["progress_usd"] == pytest.approx(5000)
    assert st["target"]["passed"] is False                         # 2 of 5 days


def test_dll_risk_flag_before_breach():
    j = _j()
    jr.add_trade(j, "ETF_DH_100K", "long", 2, 80.0, "2026-12-01T09:00",
                 exit=76.0, exit_time="2026-12-01T10:00")          # -800 today
    jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-12-01T11:00", stop=72.0)
    jr.mark(j, "ETF_DH_100K", 80.0, "2026-12-01T11:05")
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 1))
    assert st["dll_headroom_today"] == pytest.approx(700)
    assert any(f.startswith("RISK") and "DLL" in f for f in st["flags"])  # $800 stop risk > $700


def test_dll_breach_flag():
    j = _j()
    jr.add_trade(j, "ETF_DH_100K", "long", 2, 80.0, "2026-12-01T09:00",
                 exit=72.4, exit_time="2026-12-01T10:00")          # -1520
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 1))
    assert any(f.startswith("BREACH: daily") for f in st["flags"])


def test_open_trade_without_stop_flagged():
    j = _j()
    jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-12-01T09:00")
    jr.mark(j, "ETF_DH_100K", 80.0)
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 1))
    assert any("without a recorded stop" in f for f in st["flags"])


def test_weekly_requirement_flag():
    j = _j()
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 2))
    assert any(f.startswith("ACTIVITY") for f in st["flags"])
    jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, "2026-11-30T09:00",
                 exit=80.5, exit_time="2026-11-30T09:30")
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 2))
    assert not any(f.startswith("ACTIVITY") for f in st["flags"])


def test_atd_and_phidias_consistency():
    j = _j("ETF_DH_100K", "funded")
    for day, px in (("2026-11-30", 85.0), ("2026-12-01", 81.0), ("2026-12-02", 80.2)):
        jr.add_trade(j, "ETF_DH_100K", "long", 1, 80.0, f"{day}T09:00",
                     exit=px, exit_time=f"{day}T10:00")            # +500, +100, +20
    st = jr.status(j, "ETF_DH_100K", today=date(2026, 12, 3))
    assert st["atd"]["count"] == 1                                 # only the $500 day
    assert st["atd"]["next_day_needs_usd"] == pytest.approx(250)
    p = _j("PHIDIAS_PREMIUM_100K", "funded")
    jr.add_trade(p, "PHIDIAS_PREMIUM_100K", "long", 1, 80.0, "2026-11-30T09:00",
                 exit=90.0, exit_time="2026-11-30T10:00")          # +1000
    jr.add_trade(p, "PHIDIAS_PREMIUM_100K", "long", 1, 80.0, "2026-12-01T09:00",
                 exit=81.0, exit_time="2026-12-01T10:00")          # +100
    st = jr.status(p, "PHIDIAS_PREMIUM_100K", today=date(2026, 12, 2))
    assert any(f.startswith("CONSISTENCY") for f in st["flags"])
    assert "dll_headroom_today" not in st


def test_cli_roundtrip(tmp_path, capsys):
    jp = str(tmp_path / "j.json")
    assert cli.main(["--journal", jp, "init", "ETF_DH_100K"]) == 0
    assert cli.main(["--journal", jp, "add", "ETF_DH_100K", "long", "1", "80", "2026-11-30T09:00",
                     "--stop", "79", "--fees", "1.94"]) == 0
    assert cli.main(["--journal", jp, "close", "1", "80.5", "2026-11-30T10:00"]) == 0
    assert cli.main(["--journal", jp, "list"]) == 0
    assert cli.main(["--journal", jp, "export", str(tmp_path / "t.csv")]) == 0
    assert "net_usd" in (tmp_path / "t.csv").read_text()
    assert cli.main(["--journal", jp, "close", "1", "81", "2026-11-30T11:00"]) == 1
