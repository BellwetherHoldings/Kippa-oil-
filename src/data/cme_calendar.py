"""
CME/NYMEX business-day calendar and the CL last-trade rule (defect 5).

Holidays modelled (US exchange holidays on which CME energy futures have no
regular settlement): New Year's Day, Martin Luther King Jr. Day, Presidents'
Day, Good Friday, Memorial Day, Juneteenth (from 2022), Independence Day,
Labor Day, Thanksgiving, Christmas — with the usual Saturday->Friday and
Sunday->Monday observance. [unverified] against CME's own yearly holiday
calendar page (not saved); special one-off closures (e.g. national days of
mourning) are NOT modelled. This replaces the old weekends + Jan 1/Jul 4/
Dec 25 approximation.

CL rule (CME Rulebook ch. 200, "Termination of Trading"): trading terminates
3 business days before the 25th calendar day of the month prior to the
contract month; if the 25th is not a business day, 3 business days before
the last business day preceding the 25th. [unverified: rule text not saved
this session; it is the rule the 2026-11-28 edge test already used]
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Iterable


def _nth_weekday(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y: int, m: int, weekday: int) -> date:
    d = date(y, m + 1, 1) - timedelta(days=1) if m < 12 else date(y, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(y: int) -> date:
    # Anonymous Gregorian algorithm
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(y, month, day)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=None)
def holidays(y: int) -> frozenset[date]:
    h = {
        _observed(date(y, 1, 1)),
        _nth_weekday(y, 1, 0, 3),            # MLK
        _nth_weekday(y, 2, 0, 3),            # Presidents'
        _easter(y) - timedelta(days=2),      # Good Friday
        _last_weekday(y, 5, 0),              # Memorial
        _observed(date(y, 7, 4)),
        _nth_weekday(y, 9, 0, 1),            # Labor
        _nth_weekday(y, 11, 3, 4),           # Thanksgiving
        _observed(date(y, 12, 25)),
    }
    if y >= 2022:
        h.add(_observed(date(y, 6, 19)))     # Juneteenth
    # New Year's Day of y+1 falling on Saturday is observed Fri Dec 31 of y;
    # exchanges have generally NOT closed on that Friday, so it is excluded.
    h = {d for d in h if d.year == y and not (d.month == 12 and d.day == 31)}
    return frozenset(h)


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def business_days_before(d: date, n: int) -> date:
    while n:
        d -= timedelta(days=1)
        if is_business_day(d):
            n -= 1
    return d


def cl_last_trade(year: int, month: int) -> date:
    """Last trade date of the CL contract for delivery month (year, month)."""
    py, pm = (year, month - 1) if month > 1 else (year - 1, 12)
    d25 = date(py, pm, 25)
    if not is_business_day(d25):
        d25 = business_days_before(d25, 1)
    return business_days_before(d25, 3)


def roll_sessions(days: Iterable[date]) -> set[date]:
    """First traded session after each CL last-trade date within `days`."""
    ds = sorted(set(days))
    if not ds:
        return set()
    out: set[date] = set()
    import bisect
    for y in range(ds[0].year, ds[-1].year + 2):
        for m in range(1, 13):
            lt = cl_last_trade(y, m)
            i = bisect.bisect_right(ds, lt)
            if 0 < i < len(ds):
                out.add(ds[i])
    return out
