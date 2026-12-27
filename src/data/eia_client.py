"""
Kippa Oil Intelligence Platform — EIA Data Client
Pulls weekly U.S. commercial crude inventories (ex-SPR) and WTI spot prices
from the EIA v2 API.

Setup:
    pip install requests pandas python-dotenv

    Create a .env file in the repo root containing:
        EIA_API_KEY=your_key_here

Usage:
    python src/data/eia_client.py

Outputs:
    data/crude_inventories.csv  (period, value, weekly_change)
    data/wti_prices.csv         (date, close)

Governed by docs/004_Data_Layer.md. The API key is loaded from .env
(gitignored) and is never logged, printed, or included in error messages.

No-key fallback: when EIA_API_KEY is absent, every fetch in this module
falls back to EIA's public, keyless history spreadsheets
(https://www.eia.gov/dnav/pet/hist_xls/<SERIES><w|d>.xls) — the same
series, published by EIA itself, the file behind each "Download Series
History" link. Each pull records which path was used in
data/eia_source.json so the provenance is never ambiguous.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"

load_dotenv(REPO_ROOT / ".env")

EIA_INVENTORY_URL = "https://api.eia.gov/v2/petroleum/stoc/wstk/data/"
EIA_SPOT_PRICE_URL = "https://api.eia.gov/v2/petroleum/pri/spt/data/"

INVENTORY_SERIES = "WCESTUS1"  # U.S. commercial crude stocks, excl. SPR (kbbl)
WTI_SPOT_SERIES = "RWTC"       # Cushing, OK WTI spot price FOB ($/bbl)

MAX_ROWS_PER_CALL = 5000       # EIA v2 API page size cap
REQUEST_TIMEOUT = 30           # seconds
MAX_PAGES = 200                # hard stop against runaway pagination

_RETRY = Retry(
    total=4,
    backoff_factor=2,          # 2s, 4s, 8s, 16s
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET",),
)


def _api_key() -> str:
    key = os.getenv("EIA_API_KEY")
    if not key:
        raise RuntimeError(
            "EIA_API_KEY not found. Add it to your .env file in the repo root."
        )
    return key


def has_api_key() -> bool:
    """True if an EIA key is configured. Never returns or logs the key."""
    return bool(os.getenv("EIA_API_KEY"))


# ---------------------------------------------------------------------------
# Keyless public path: EIA "Download Series History" spreadsheets
# ---------------------------------------------------------------------------

PUBLIC_XLS_URL = "https://www.eia.gov/dnav/pet/hist_xls/{code}{freq}.xls"
_SOURCE_LOG: dict[str, dict] = {}


def _public_xls(code: str, freq: str, start: str = "2010-01-01") -> pd.DataFrame:
    """
    Fetch one EIA petroleum series from its public history spreadsheet.
    code: EIA series code without prefix/suffix (e.g. 'WCESTUS1').
    freq: 'w' (weekly) or 'd' (daily). Returns columns: period, value.
    """
    import io

    url = PUBLIC_XLS_URL.format(code=code, freq=freq)
    with _session() as session:
        try:
            # NO User-Agent OVERRIDE ON PURPOSE. This sent "Mozilla/5.0",
            # and on 2026-12-27 eia.gov began answering that with 403 while
            # serving requests' own identity (python-requests/2.34) a 200.
            # Every fresh clone therefore failed its first data_pull, leaving
            # the terminal with no wti_prices.csv, no crude_inventories.csv
            # and a composite running on four of seven components.
            #
            # The fix is to stop claiming to be a browser rather than to pick
            # a better disguise: a half-written "Mozilla/5.0" was never true,
            # it is what the block targets, and the library's real name works.
            resp = session.get(url, timeout=REQUEST_TIMEOUT * 2)
            resp.raise_for_status()
        except requests.RequestException as exc:
            status = getattr(exc.response, "status_code", "n/a")
            raise RuntimeError(
                f"EIA public spreadsheet fetch failed ({url}, status: {status})."
            ) from None
    buf = io.BytesIO(resp.content)
    raw = None
    for engine in ("calamine", "xlrd"):
        try:
            raw = pd.read_excel(buf, sheet_name="Data 1", header=None,
                                skiprows=3, engine=engine)
            break
        except (ImportError, ValueError):
            buf.seek(0)
            continue
    if raw is None:
        raise RuntimeError(
            "Cannot parse EIA .xls: install python-calamine or xlrd.")
    df = raw.iloc[:, :2].copy()
    df.columns = ["period", "value"]
    df["period"] = pd.to_datetime(df["period"], errors="coerce")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = (df.dropna()
          .drop_duplicates(subset=["period"], keep="last")
          .sort_values("period"))
    df = df[df["period"] >= pd.Timestamp(start)].reset_index(drop=True)
    if df.empty:
        raise RuntimeError(f"EIA public spreadsheet {url} had no rows.")
    _SOURCE_LOG[code] = {
        "path": "public_xls",
        "url": url,
        "last_period": str(df["period"].iloc[-1].date()),
        "rows": len(df),
    }
    return df


def _split_series_id(series_id: str) -> tuple[str, str]:
    """'PET.WPULEUS3.W' -> ('WPULEUS3', 'w')."""
    parts = series_id.split(".")
    if len(parts) == 3:
        return parts[1], parts[2].lower()
    return series_id, "w"


def _session() -> requests.Session:
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=_RETRY))
    return session


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

def _paginate_eia(url: str, params: dict) -> list[dict]:
    """Fetch every page of an EIA v2 endpoint, returning the combined rows.

    Errors are re-raised with the request URL stripped so the API key
    (a query parameter) never appears in tracebacks or logs.
    """
    key = _api_key()
    all_rows: list[dict] = []
    offset = 0

    with _session() as session:
        for _ in range(MAX_PAGES):
            page_params = {
                **params,
                "api_key": key,
                "offset": offset,
                "length": MAX_ROWS_PER_CALL,
            }
            try:
                resp = session.get(url, params=page_params, timeout=REQUEST_TIMEOUT)
                resp.raise_for_status()
            except requests.RequestException as exc:
                status = getattr(exc.response, "status_code", "n/a")
                raise RuntimeError(
                    f"EIA API request failed (endpoint: {url}, "
                    f"status: {status}, offset: {offset})."
                ) from None  # drop original exception: its URL contains the key

            payload = resp.json()
            response = payload.get("response")
            if not isinstance(response, dict):
                raise RuntimeError(
                    f"Unexpected EIA API payload shape at offset {offset}: "
                    f"missing 'response' object."
                )

            rows = response.get("data", [])
            if not rows:
                break

            all_rows.extend(rows)
            offset += len(rows)

            total = int(response.get("total", 0))
            if offset >= total:
                break
        else:
            raise RuntimeError(
                f"Pagination exceeded {MAX_PAGES} pages — aborting as a "
                f"safeguard. Check the query parameters."
            )

    return all_rows


def _to_frame(
    rows: list[dict],
    date_col: str,
    value_col: str,
    label: str,
) -> pd.DataFrame:
    """Convert raw EIA rows to a clean two-column frame, sorted and deduped."""
    if not rows:
        raise RuntimeError(f"No {label} data returned from EIA.")

    df = pd.DataFrame(rows)[["period", "value"]]
    df.columns = [date_col, value_col]
    df[date_col] = pd.to_datetime(df[date_col])
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce")

    df = (
        df.dropna(subset=[value_col])
        .drop_duplicates(subset=[date_col], keep="last")
        .sort_values(date_col)
        .reset_index(drop=True)
    )
    if df.empty:
        raise RuntimeError(f"All {label} rows were empty or non-numeric.")
    return df


# ---------------------------------------------------------------------------
# EIA: generic series fetch (v1-style series IDs via the v2 passthrough)
# ---------------------------------------------------------------------------

def _keyed_series(series_id: str, start: str = "2010-01-01") -> pd.DataFrame:
    """
    Fetch any EIA series by its v1-style ID (e.g. 'PET.WPULEUS3.W') via the
    v2 /seriesid/ passthrough. Returns columns: period, value (sorted asc).
    Keyed EIA v2 API path only; the public get_* wrapper adds the keyless fallback.
    """
    rows = _paginate_eia(
        f"https://api.eia.gov/v2/seriesid/{series_id}",
        {"start": start},
    )
    if not rows:
        raise RuntimeError(f"No data returned for EIA series {series_id}.")

    df = pd.DataFrame(rows)[["period", "value"]]
    df["period"] = pd.to_datetime(df["period"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return (
        df.dropna(subset=["value"])
        .drop_duplicates(subset=["period"], keep="last")
        .sort_values("period")
        .reset_index(drop=True)
    )


# ---------------------------------------------------------------------------
# EIA: weekly crude inventories
# ---------------------------------------------------------------------------

def _keyed_crude_inventories(start: str = "2010-01-01") -> pd.DataFrame:
    """
    Fetch weekly U.S. commercial crude inventories (ex-SPR) from EIA v2 API.
    Series WCESTUS1 — thousand barrels.

    Returns columns: period, value, weekly_change.
    Keyed EIA v2 API path only; the public get_* wrapper adds the keyless fallback.
    """
    rows = _paginate_eia(
        EIA_INVENTORY_URL,
        {
            "frequency": "weekly",
            "data[0]": "value",
            "facets[series][]": INVENTORY_SERIES,
            "start": start,
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
        },
    )
    df = _to_frame(rows, "period", "value", "inventory")
    df["weekly_change"] = df["value"].diff()
    return df


# ---------------------------------------------------------------------------
# EIA: WTI spot prices
# ---------------------------------------------------------------------------

def _keyed_wti_prices(start: str = "2010-01-01") -> pd.DataFrame:
    """
    Fetch WTI Cushing spot price FOB (daily) from EIA v2 API.
    Series RWTC — dollars per barrel.

    Returns columns: date, close.
    Keyed EIA v2 API path only; the public get_* wrapper adds the keyless fallback.
    """
    rows = _paginate_eia(
        EIA_SPOT_PRICE_URL,
        {
            "frequency": "daily",
            "data[0]": "value",
            "facets[series][]": WTI_SPOT_SERIES,
            "start": start,
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
        },
    )
    return _to_frame(rows, "date", "close", "WTI price")


# ---------------------------------------------------------------------------
# Public entry points: keyed API when EIA_API_KEY is set, keyless fallback
# otherwise AND whenever the keyed call fails (bad/expired key, quota, 403).
# The key is never logged: error messages from _paginate_eia are already
# stripped of the request URL, and _SOURCE_LOG stores only booleans/paths.
# ---------------------------------------------------------------------------

def _with_fallback(code: str, keyed, public):
    if has_api_key():
        try:
            df = keyed()
            _SOURCE_LOG[code] = {"path": "keyed_api",
                                 "last_period": str(pd.to_datetime(
                                     df.iloc[-1, 0]).date()),
                                 "rows": len(df)}
            return df
        except RuntimeError as exc:
            note = str(exc)
            key = os.getenv("EIA_API_KEY") or ""
            if key and key in note:            # belt and braces
                note = note.replace(key, "<redacted>")
            df = public()
            _SOURCE_LOG[code]["keyed_api_error"] = note[:200]
            return df
    return public()


def get_series(series_id: str, start: str = "2010-01-01") -> pd.DataFrame:
    """Any EIA series by v1-style id ('PET.WPULEUS3.W'): columns period, value."""
    code, freq = _split_series_id(series_id)
    return _with_fallback(code, lambda: _keyed_series(series_id, start),
                          lambda: _public_xls(code, freq, start))


def get_crude_inventories(start: str = "2010-01-01") -> pd.DataFrame:
    """Weekly US commercial crude ex-SPR (WCESTUS1, kbbl): period, value, weekly_change."""
    def public():
        df = _public_xls(INVENTORY_SERIES, "w", start)
        df["weekly_change"] = df["value"].diff()
        return df
    return _with_fallback(INVENTORY_SERIES,
                          lambda: _keyed_crude_inventories(start), public)


def get_wti_prices(start: str = "2010-01-01") -> pd.DataFrame:
    """WTI Cushing spot (RWTC, $/bbl): date, close."""
    return _with_fallback(
        WTI_SPOT_SERIES, lambda: _keyed_wti_prices(start),
        lambda: _public_xls(WTI_SPOT_SERIES, "d", start).rename(
            columns={"period": "date", "value": "close"}))


def _write_source_log() -> None:
    """Record which path (keyed API or public spreadsheet) produced the data."""
    import json
    from datetime import datetime, timezone
    out = {
        "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "api_key_configured": has_api_key(),   # boolean only, never the key
        "series": _SOURCE_LOG,
    }
    (DATA_DIR / "eia_source.json").write_text(json.dumps(out, indent=2))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    print("Pulling EIA weekly crude inventories (ex-SPR)"
          + (" via EIA API key (keyless fallback on failure)" if has_api_key()
             else " via public no-key spreadsheets") + "...")
    inv = get_crude_inventories()
    inv_path = DATA_DIR / "crude_inventories.csv"
    inv.to_csv(inv_path, index=False)
    print(f"  {len(inv)} weekly observations → data/crude_inventories.csv")
    print(f"  Latest: {inv['period'].iloc[-1].date()} | "
          f"Level: {inv['value'].iloc[-1]:,.0f} kbbl | "
          f"Change: {inv['weekly_change'].iloc[-1]:+,.0f} kbbl")

    print("\nPulling WTI Cushing spot prices (RWTC)...")
    wti = get_wti_prices()
    wti_path = DATA_DIR / "wti_prices.csv"
    wti.to_csv(wti_path, index=False)
    print(f"  {len(wti)} daily closes → data/wti_prices.csv")
    print(f"  Latest: {wti['date'].iloc[-1].date()} | ${wti['close'].iloc[-1]:.2f}")

    _write_source_log()
    print("\nDone. Next step: compute the 5-year-average inventory surprise signal.")


if __name__ == "__main__":
    main()
