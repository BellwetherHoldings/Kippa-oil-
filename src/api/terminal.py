"""
Kippa terminal — a local, read-only oil screen.

Serves one page on 127.0.0.1 that shows what the platform currently
believes, with the date on every number and the backtest verdict kept
beside the signal.

    python src/cli/oil.py terminal serve        (or: the double-click starter)

Design rules, from docs/001 invariants and the owner's standing orders:
  - READ ONLY. It renders published artifacts. It never recomputes a
    score, never edits weights, and has no path to a broker.
  - LOCAL ONLY. Binds 127.0.0.1. Never serves a key to the browser.
  - DATED. Every panel carries the date of its data. A missing value
    renders as "no data", never as zero and never interpolated.
  - HONEST. The "no edge" backtest result sits next to the signal, and a
    risk score built on unscored events says so on its face.
"""

from __future__ import annotations

import csv
import json
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.api import layers as layer_pkg  # noqa: E402
from src.api import views as view_pkg  # noqa: E402
from src.api import autorun  # noqa: E402

DATA_DIR = _REPO_ROOT / "data"
PAGE = Path(__file__).resolve().parent / "terminal.html"

HOST = "127.0.0.1"
PORT = 8787

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """The terminal keeps its own data current.

    Scheduling used to be "external by design" and no cron was ever created,
    so all four workflows had never run. Nothing outside this process is
    required now. The clock triggers it, not a request, so the terminal
    still has no write route.
    """
    autorun.start()
    try:
        yield
    finally:
        autorun.stop()


app = FastAPI(title="Kippa Terminal", docs_url=None, redoc_url=None,
              lifespan=_lifespan)


# ---------------------------------------------------------------- helpers

def _artifact(name: str) -> dict[str, Any] | None:
    path = DATA_DIR / f"{name}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _age_days(stamp: str | None) -> int | None:
    if not stamp:
        return None
    text = str(stamp)[:10]
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return (date.today() - datetime.strptime(text, fmt).date()).days
        except ValueError:
            continue
    return None


def _field(artifact: dict | None, *path: str) -> Any:
    if not artifact:
        return None
    node: Any = artifact.get("data", {})
    for step in path:
        if not isinstance(node, dict):
            return None
        node = node.get(step)
    return node


def _stamp(artifact: dict | None) -> str | None:
    if not artifact:
        return None
    return _field(artifact, "as_of") or artifact.get("finished_utc")


# ------------------------------------------------------------- endpoints

@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    if not PAGE.exists():
        return HTMLResponse("<h1>terminal.html is missing</h1>", status_code=500)
    return HTMLResponse(PAGE.read_text())


@app.get("/d/{key}", response_class=HTMLResponse)
def single_domain(key: str) -> HTMLResponse:
    """One domain, on its own, so it can own a screen.

    Same page; the hash tells it which domain to open and to hide the rest.
    Lets a second monitor sit on Positioning while the laptop shows Overall.
    """
    if view_pkg.get(key) is None:
        return HTMLResponse(
            f"<h1>No domain named '{key}'</h1>"
            "<p><a href='/'>Back to the terminal</a></p>", status_code=404)
    if not PAGE.exists():
        return HTMLResponse("<h1>terminal.html is missing</h1>", status_code=500)
    return HTMLResponse(PAGE.read_text().replace(
        "<body>", f"<body data-only-domain=\"{key}\">", 1))


@app.get("/api/autorun")
def autorun_status() -> JSONResponse:
    """Read-only. Says when the data was last refreshed and when next."""
    return JSONResponse(autorun.status())


@app.get("/api/board")
def board() -> JSONResponse:
    """The headline panels. Every entry carries its own date and age."""
    composite = _artifact("composite_signal")
    strategy = _artifact("strategy_recommendation")
    risk = _artifact("risk_assessment")
    confidence = _artifact("signal_confidence")
    backtest = _artifact("backtest_report")
    geo = _artifact("geopolitical_risk")
    forecast = _artifact("price_forecast")

    panels = [
        _panel(
            "signal", "Overall signal", composite,
            _field(composite, "composite_score"),
            _field(composite, "label"),
            "One number from seven inputs. Above zero leans higher prices, "
            "below zero leans lower. Near zero means no clear lean.",
        ),
        _panel(
            "stance", "What it suggests", strategy,
            _upper_or_none(_field(strategy, "stance", "direction")),
            _stance_sub(strategy),
            "The platform's suggested posture. FLAT means it is not "
            "suggesting a trade. This is a recommendation to read, never "
            "an order — nothing here can place a trade.",
        ),
        _panel(
            "risk", "Risk level", risk,
            _field(risk, "overall_risk_score"),
            f"{_field(risk, 'overall_risk_level') or '—'}"
            f" · top: {_field(risk, 'top_risk') or '—'}",
            "How exposed the picture looks, 0 to 100. Higher means more "
            "ways for this to go wrong.",
        ),
        _panel(
            "confidence", "Confidence", confidence,
            _field(confidence, "confidence_score"),
            _field(confidence, "confidence_tier"),
            "How much the platform trusts its own inputs right now, 0 to "
            "100. Low confidence usually means the data has gone old.",
        ),
        _panel(
            "forecast", "4-week price view", forecast,
            _field(forecast, "point_forecast"),
            _forecast_band(forecast),
            "A fundamentals-only estimate of where WTI sits in four weeks, "
            "with its 95% range. A wide range means the model does not know.",
        ),
        _panel(
            "geo", "Geopolitical risk", geo,
            _field(geo, "risk_score"),
            _geo_sub(geo),
            "Supply risk from conflict and shipping chokepoints, 0 to 100. "
            "Read the warning below it: events the rubric could not score "
            "count as zero, which can make this look calmer than it is.",
            caveat=_geo_caveat(geo),
            note=_geo_note(geo),
        ),
    ]

    return JSONResponse(
        {
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "panels": panels,
            "edge": _edge_block(backtest),
            "integrity": _integrity_block(composite, geo),
            "price": _price_block(),
        }
    )


def _panel(key, title, artifact, value, sub, help_text, caveat=None,
           note=None) -> dict[str, Any]:
    stamp = _stamp(artifact)
    age = _age_days(stamp)
    return {
        "key": key,
        "title": title,
        "value": value,
        "sub": sub,
        "as_of": stamp,
        "age_days": age,
        "missing": artifact is None or value is None,
        "help": help_text,
        # When set, the headline number understates reality and the UI must
        # not render it as reassuring. Honesty beats a tidy green panel.
        "caveat": caveat,
        # Neutral scope/context. Never changes the panel's tone — unlike
        # caveat, a note does not mean the number is wrong.
        "note": note,
    }


# A panel must warn when a number is understated and stay quiet when it is
# not. Keying the warning off len(unscored_events) failed that: five events
# are excluded from this score ON PURPOSE (LNG rather than crude, a
# diplomatic catalyst, a direction the registry records as ambiguous), and
# flagging those as "understated" lights the warning permanently, which
# teaches the reader to skip it. The engine now separates a genuine failure
# to measure from a deliberate exclusion; the panel follows that split.

def _geo_sub(geo: dict | None) -> str:
    level = _field(geo, "risk_level") or "—"
    failed = _field(geo, "unmeasured_event_count") or 0
    if failed:
        return f"{level} as scored · {failed} event(s) could not be measured"
    excluded = _field(geo, "excluded_by_design_count") or 0
    if excluded:
        return f"{level} · {excluded} event(s) out of scope by design"
    return str(level)


def _geo_caveat(geo: dict | None) -> str | None:
    """A real measurement failure, or a measurement behind its own evidence,
    earns the amber treatment. The second was missing: on 2027-01-02 the
    panel read 17.7 "low", un-flagged, while the registry held evidence that
    strikes on Iran had resumed."""
    from src.intelligence.geopolitical.engine import gap_note
    gap = gap_note(geo)
    if gap and _field(geo, "measurement_complete") is not False:
        return gap
    if _field(geo, "measurement_complete") is False:
        failed = _field(geo, "unmeasured_event_count") or 0
        share = _field(geo, "unmeasured_seaborne_trade_share")
        worst = _field(geo, "unmeasured_severity_max")
        bits = [
            f"This number is understated. {failed} active or monitored "
            f"event(s) scored zero because the rubric could not read them."
        ]
        if share:
            bits.append(
                f"Chokepoints carrying {share:.0%} of seaborne oil trade are "
                f"NOT being measured — that is unmeasured exposure, not "
                f"measured safety."
            )
        if worst is not None:
            bits.append(f"The worst of them is hand-rated {worst}/10.")
        bits.append("Treat it as 'not measured', not 'all clear'.")
        if gap:
            bits.append(gap)
        return " ".join(bits)

    return None


def _geo_note(geo: dict | None) -> str | None:
    """Measured, but some events sit outside the rubric on purpose.

    Worth stating plainly; NOT worth the amber treatment. A caveat means the
    number is wrong; a note means the number is right and here is its scope.
    Routing this through `caveat` would have painted a fully measured panel
    as understated.
    """
    if _field(geo, "measurement_complete") is False:
        return None                      # the caveat is already carrying it
    excluded = _field(geo, "excluded_by_design") or []
    if not excluded:
        return None
    names = ", ".join(e["id"] for e in excluded[:3])
    more = f" and {len(excluded) - 3} more" if len(excluded) > 3 else ""
    return (
        f"Not a gap: {len(excluded)} event(s) sit outside this score by "
        f"design ({names}{more}) — gas rather than crude, diplomacy, or a "
        f"direction the registry records as ambiguous. Every crude chokepoint "
        f"on this score is measured."
    )


def _upper_or_none(value: Any) -> str | None:
    """Absent stays absent. A placeholder here would render as a real value."""
    return value.upper() if isinstance(value, str) and value else None


def _stance_sub(strategy: dict | None) -> str:
    size = _field(strategy, "stance", "suggested_size_0_1")
    conviction = _field(strategy, "stance", "conviction_0_1")
    bits = []
    if size is not None:
        bits.append(f"size {size * 100:.0f}% of normal")
    if conviction is not None:
        bits.append(f"conviction {conviction:.2f}")
    return " · ".join(bits) if bits else "—"


def _forecast_band(forecast: dict | None) -> str | None:
    interval = _field(forecast, "interval_95")
    if not isinstance(interval, (list, tuple)) or len(interval) != 2:
        return None
    low, high = interval
    return f"95%: ${low:,.2f} – ${high:,.2f}"


def _edge_block(backtest: dict | None) -> dict[str, Any]:
    """The backtest verdict, pinned next to the signal. Never hidden."""
    if not backtest:
        return {
            "available": False,
            "headline": "No backtest on file.",
            "detail": "Run `oil backtest run`. Until then the signal is unvalidated.",
            "signals": [],
        }

    signals = _field(backtest, "signals") or []
    sample = _field(backtest, "sample") or {}
    drift = _field(backtest, "drift") or {}

    rows = []
    for sig in signals:
        name = sig.get("signal")
        rows.append(
            {
                "name": name,
                "verdict_1w": sig.get("verdict_1w"),
                "ic_1w": sig.get("ic_spearman_1w"),
                "observations": sig.get("observations") or sample.get("weeks"),
                "drift": bool((drift.get(name) or {}).get("drift_detected")),
                "ic_first_half": (drift.get(name) or {}).get("ic_first_half"),
                "ic_second_half": (drift.get(name) or {}).get("ic_second_half"),
            }
        )

    not_predictive = [r["name"] for r in rows if r["verdict_1w"] == "not predictive"]
    drifted = [r["name"] for r in rows if r["drift"]]

    headline = "No measured edge."
    if rows and not not_predictive:
        headline = "Some predictive signal measured — read the detail."

    detail = (
        f"Tested over {sample.get('weeks', '?')} weeks "
        f"({sample.get('from', '?')} to {sample.get('to', '?')}). "
    )
    if not_predictive:
        detail += f"Not predictive: {', '.join(not_predictive)}. "
    if drifted:
        detail += (
            f"Sign-flipped between the first and second half of the sample: "
            f"{', '.join(drifted)} — what worked early reversed later."
        )

    return {
        "available": True,
        "headline": headline,
        "detail": detail.strip(),
        "as_of": _field(backtest, "as_of"),
        "signals": rows,
        "not_backtestable": _field(backtest, "not_backtestable_yet") or [],
    }


def _integrity_block(composite: dict | None, geo: dict | None) -> dict[str, Any]:
    """Things that make the numbers above mean less than they appear to."""
    notes: list[str] = []

    from src.intelligence.geopolitical.engine import gap_note
    gap = gap_note(geo)

    for warning in (composite or {}).get("warnings", []) or []:
        # The composite re-publishes the geo engine's own gap warning. Drop
        # that copy: the shared wording goes FIRST instead, because during an
        # escalation it is the single most important line on the screen.
        if gap and str(warning).startswith("MEASUREMENT IS"):
            continue
        notes.append(str(warning))

    unscored = _field(geo, "unscored_events") or []
    staleness = _field(geo, "staleness_days")
    active = _field(geo, "active_events") or []

    if unscored:
        notes.insert(
            0,
            f"{len(unscored)} active or monitored event(s) count as ZERO in "
            f"the geopolitical score because the rubric could not score them. "
            f"A low risk number here means 'not measured', not 'not happening'.",
        )
    # staleness_days is the age of the OLDEST MEASUREMENT behind the score.
    # This line used to call it "newest sourced geopolitical evidence", which
    # sat directly above a warning that evidence was dated today — the screen
    # contradicting itself one line apart. When the gap note is present it
    # already says this, correctly, so the line is not repeated.
    if not gap and staleness is not None and staleness > 14:
        notes.insert(
            1 if unscored else 0,
            f"The measurements behind the geopolitical score are up to "
            f"{staleness} days old. Refresh the event registry before "
            f"trusting the risk number.",
        )
    if gap:
        notes.insert(0, gap)

    return {
        "unscored_events": [
            e if isinstance(e, str) else (e.get("id") or str(e)) for e in unscored
        ],
        "active_events": len(active) if isinstance(active, list) else None,
        "staleness_days": staleness,
        "notes": notes,
        "count": len(notes),
    }


def _price_block() -> dict[str, Any]:
    """Daily closes for the chart. Gaps are left as gaps."""
    path = DATA_DIR / "wti_live.csv"
    if not path.exists():
        return {"available": False, "reason": "data/wti_live.csv not found.",
                "series": [], "as_of": None}
    series: list[dict[str, Any]] = []
    try:
        with path.open(newline="") as fh:
            for row in csv.DictReader(fh):
                raw = row.get("close")
                if not row.get("date") or raw in (None, ""):
                    continue
                try:
                    series.append({"date": row["date"], "close": round(float(raw), 2)})
                except ValueError:
                    continue
    except OSError as exc:
        return {"available": False, "reason": str(exc), "series": [], "as_of": None}

    if not series:
        return {"available": False, "reason": "No usable rows.",
                "series": [], "as_of": None}

    return {
        "available": True,
        "series": series,
        "as_of": series[-1]["date"],
        "latest": series[-1]["close"],
        "instrument": "WTI front-month futures (CL=F)",
    }


@app.get("/api/layers")
def list_layers() -> JSONResponse:
    found = layer_pkg.discover()
    return JSONResponse(
        {
            "layers": [layer.describe() for layer in found],
            "import_errors": [
                {"module": name, "error": err}
                for name, err in layer_pkg.import_errors.items()
            ],
        }
    )


@app.get("/api/layers/{key}")
def layer_data(key: str) -> JSONResponse:
    for layer in layer_pkg.discover():
        if layer.key() == key:
            result = layer.safe_load()
            return JSONResponse(
                {
                    **layer.describe(),
                    "as_of": result.as_of,
                    "age_days": result.age_days(),
                    "health": result.health,
                    "message": result.message,
                    "summary": result.summary,
                    "units": result.units,
                    "points": result.points,
                    "extra": result.extra,
                }
            )
    return JSONResponse({"error": f"No layer named '{key}'."}, status_code=404)


@app.get("/api/views")
def list_views() -> JSONResponse:
    """The domain nav. Auto-discovered, so adding a domain is a file."""
    return JSONResponse(
        {
            "views": [v.describe() for v in view_pkg.discover()],
            "import_errors": [
                {"module": name, "error": err}
                for name, err in view_pkg.import_errors.items()
            ],
        }
    )


@app.get("/api/views/{key}")
def view_detail(key: str) -> JSONResponse:
    view = view_pkg.get(key)
    if view is None:
        return JSONResponse({"error": f"No view named '{key}'."}, status_code=404)
    d = view.safe_detail()
    return JSONResponse(
        {
            **view.describe(),
            "as_of": d.as_of,
            "age_days": d.age_days(),
            "health": d.health,
            "message": d.message,
            "headline": d.headline,
            "headline_label": d.headline_label,
            "level": d.level,
            "summary": d.summary,
            "notes": d.notes,
            "markers": d.markers,
            "series": d.series,
            "series_label": d.series_label,
            "metrics": [
                {
                    "label": m.label, "value": m.value, "as_of": m.as_of,
                    "units": m.units, "context": m.context, "tone": m.tone,
                    "extreme": m.extreme,
                }
                for m in d.metrics
            ],
        }
    )


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse(
        {
            "ok": True,
            "artifacts_present": len(list(DATA_DIR.glob("*.json"))),
            "page_present": PAGE.exists(),
        }
    )


def serve(host: str = HOST, port: int = PORT) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="warning")
