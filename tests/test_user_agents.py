"""Two data sources want opposite User-Agents, so there is no blanket rule.

Measured 2026-12-27, every cell a real request:

    host                            no override   "Mozilla/5.0"
    www.eia.gov                         200            403
    query1.finance.yahoo.com            429            200
    publicreporting.cftc.gov            200            200

EIA's refusal of "Mozilla/5.0" broke EVERY FRESH CLONE: the first data_pull
failed, wti_prices.csv and crude_inventories.csv were never written, and the
terminal ran its composite on four of seven components behind three "not
found" warnings. The first fix stripped the header from all six call sites,
which repaired EIA and broke Yahoo. These tests exist so neither half can be
undone by a later tidy-up.
"""

from __future__ import annotations

from pathlib import Path

from src.data.user_agents import headers_for, why

ROOT = Path(__file__).resolve().parents[1]


def test_eia_gets_no_override_so_the_library_sends_its_real_name():
    assert headers_for("https://www.eia.gov/dnav/pet/hist_xls/WCESTUS1w.xls") == {}


def test_yahoo_gets_the_browser_string_because_it_refuses_every_honest_one():
    h = headers_for("https://query1.finance.yahoo.com/v8/finance/chart/CL=F")
    assert h == {"User-Agent": "Mozilla/5.0"}
    assert "rate-limits" in (why("https://query1.finance.yahoo.com/x") or "")


def test_hosts_that_accept_either_get_no_override():
    """Keep the exception list as short as the evidence supports."""
    for u in ("https://publicreporting.cftc.gov/resource/6dca-aqww.json",
              "https://phidiaspropfirm.com/"):
        assert headers_for(u) == {}


def test_the_eia_client_does_not_claim_to_be_a_browser():
    """The specific regression: a 'Mozilla/5.0' here 403s and silently leaves
    a fresh clone with no data at all."""
    src = (ROOT / "src" / "data" / "eia_client.py").read_text()
    assert '"User-Agent": "Mozilla/5.0"' not in src
    assert "403" in src, "the reason must stay next to the code"


def test_the_yahoo_callers_still_send_one():
    """Removing it here caused 429s. All three must go through the table."""
    for f in ("src/data/live_prices.py",
              "src/engines/backtesting/edge_test.py",
              "src/engines/strategy/prop_sizing.py"):
        src = (ROOT / f).read_text()
        assert "headers_for" in src, f"{f} bypasses the per-host table"


def test_no_call_site_hardcodes_the_browser_string_any_more():
    """One table, not six scattered literals — a blanket answer is wrong when
    the hosts disagree."""
    offenders = []
    for p in (ROOT / "src").rglob("*.py"):
        if p.name == "user_agents.py":
            continue
        if '"User-Agent": "Mozilla/5.0"' in p.read_text():
            offenders.append(str(p.relative_to(ROOT)))
    assert not offenders, f"hardcoded UA outside the table: {offenders}"


def test_the_measured_table_is_recorded_in_the_module():
    src = (ROOT / "src" / "data" / "user_agents.py").read_text()
    for marker in ("www.eia.gov", "query1.finance.yahoo.com", "403", "429",
                   "MEASURED"):
        assert marker in src, f"the evidence for {marker} is not recorded"
