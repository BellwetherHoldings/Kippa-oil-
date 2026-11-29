"""Defects 4/5: CME holiday calendar, CL last-trade rule, roll-aware gaps."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.data.cme_calendar import cl_last_trade, holidays, is_business_day, roll_sessions  # noqa: E402
from src.engines.strategy.prop_sizing import market_stats  # noqa: E402


def test_moving_holidays_2026():
    h = holidays(2026)
    for d in (date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
              date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26),
              date(2026, 12, 25), date(2026, 1, 1)):
        assert d in h
    assert not is_business_day(date(2026, 7, 3))      # Jul 4 is a Saturday -> observed Fri
    assert date(2021, 6, 18) not in holidays(2021)    # Juneteenth only from 2022


def test_last_trade_skips_moving_holiday():
    # Feb-2026 contract: Jan 25 2026 is a Sunday -> last bday before = Fri Jan 23;
    # 3 business days before that, skipping MLK Monday Jan 19 -> Tue Jan 20.
    assert cl_last_trade(2026, 2) == date(2026, 1, 20)
    # Dec-2026 contract: Nov 25 2026 is a Wednesday -> Nov 20 (Fri)
    assert cl_last_trade(2026, 12) == date(2026, 11, 20)


def test_roll_sessions():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(60)]
    days = [d for d in days if is_business_day(d)]
    assert date(2026, 1, 21) in roll_sessions(days)


def test_gap_stats_exclude_roll_sessions():
    # 60 weeks of flat bars; one weekend gap (on a roll session) is huge
    rows, d, px = [], date(2025, 1, 6), 70.0
    while len(rows) < 300:
        if d.weekday() < 5:
            rows.append((d, px, px + 0.5, px - 0.5, px))
        d += timedelta(days=1)
    rolls = roll_sessions(r[0] for r in rows)
    weekend_rolls = [i for i, r in enumerate(rows) if r[0] in rolls and r[0].weekday() == 0]
    assert weekend_rolls
    i = weekend_rolls[0]
    rows[i] = (rows[i][0], px + 9.0, px + 9.5, px + 8.5, px + 9.0)
    for j in range(i + 1, len(rows)):
        dd = rows[j][0]
        rows[j] = (dd, px + 9.0, px + 9.5, px + 8.5, px + 9.0)
    st = market_stats(rows)
    assert st["wk_max"] < 1.0
    assert st["wk_excluded_roll_sessions"] >= 1
