"""
Forecast Engine — explainable 4-week WTI return forecast.

Governed by docs/017_Forecasting_System.md. v1 is a deliberately simple,
fully explainable linear model estimated on the weekly feature panel:

    fwd_ret_4w ~ surprise_z + momentum_5d + vol_20d

Every coefficient is published, the fit is reported honestly (single-digit
R² is normal for oil at this horizon), and intervals come from residual
dispersion — uncertainty is always measured (invariant #5). The
geopolitical regime is NOT in the estimation sample (registry starts
2026), so the forecast carries an explicit regime warning instead of a
silent blind spot.

Usage:
    python src/engines/forecast/engine.py

Publishes:
    data/price_forecast.json
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import DATA_DIR, Engine
from src.engines.data_processing.features import build_weekly_panel

FEATURES = ["surprise_z", "momentum_5d", "vol_20d"]
HORIZONS = {          # target column → calendar days
    "fwd_ret_1w": 7,
    "fwd_ret_4w": 28,
}

# --------------------------------------------------------------------------
# Why there is no geopolitical feature, recorded so nobody has to rediscover
# it — or, worse, add a fabricated one.
#
# The obvious "fix" for the regime-blindness warning is to regress forward
# returns on the platform's own geopolitical risk score. That was tried and
# measured on 2026-12-27. It does not work, and the numbers say why:
#
#     usable weeks with any geo value   14 of 802  (1.7%)
#     weeks with no geo value          788 of 802 (98.3%)
#     distinct values of the regressor  3
#     observations before the crisis    0
#     fitted coefficient               -0.02592
#     standard error                    0.04370
#     t-statistic                      -0.59
#     degrees of freedom                9
#
# A coefficient identified by 14 overlapping weeks inside a SINGLE episode,
# from three distinct values, with no pre-crisis variation at all, is not an
# estimate. It is a fitted artifact — and because the live forecast sits
# inside that same episode, including it would be fitting the thing it claims
# to predict. The honest move is to leave the model a fundamentals baseline,
# say so structurally rather than in a warning string, and take the regime
# information from the one component that legitimately carries it: the
# scenario simulation.
GEO_FEATURE_DIAGNOSTIC = {
    "estimable": False,
    "checked_on": "2026-12-27",
    "source_tried": "data/signal_log.jsonl geo_risk series",
    "usable_weeks": 14,
    "total_weeks": 802,
    "coverage_pct": 1.7,
    "distinct_values": 3,
    "observations_before_crisis": 0,
    "fitted_coefficient": -0.02592,
    "standard_error": 0.04370,
    "t_statistic": -0.59,
    "degrees_of_freedom": 9,
    "conclusion": (
        "Not estimable. A geopolitical regressor would be identified by 14 "
        "overlapping weeks inside one episode, from 3 distinct values, with "
        "zero pre-crisis variation. The forecast stays a fundamentals "
        "baseline; regime risk is carried by the scenario simulation, not by "
        "a fabricated coefficient."
    ),
}


def _regime_context(sim: dict | None, interval_95: list[float]) -> dict | None:
    """What the fundamentals interval leaves out, from the scenario engine.

    This is NOT a second forecast and must never be read as one. The
    simulation's scenarios are regime-specific where this regression is not,
    so the comparison shows the SIZE of the blind spot rather than filling it.
    """
    if not sim:
        return None
    scen = {s["id"]: s for s in sim.get("data", {}).get("scenarios", [])}
    rows, lo_all, hi_all = [], None, None
    for sid, s in scen.items():
        tp = s.get("terminal_percentiles") or {}
        if not tp:
            continue
        rows.append({
            "scenario": sid, "label": s.get("label", ""),
            "p5": tp.get("p5"), "p50": tp.get("p50"), "p95": tp.get("p95"),
        })
        lo_all = tp["p5"] if lo_all is None else min(lo_all, tp["p5"])
        hi_all = tp["p95"] if hi_all is None else max(hi_all, tp["p95"])
    if not rows:
        return None
    r_lo, r_hi = float(interval_95[0]), float(interval_95[1])
    outside = [r["scenario"] for r in rows
               if r["p95"] is not None and r["p95"] > r_hi]

    # The span across ALL scenarios is a union and is wider than any single
    # scenario by construction, so quoting it against one interval overstates
    # the gap. The like-for-like comparison is the baseline scenario alone:
    # same engine, same horizon, no crisis assumption layered on.
    base = next((r for r in rows if r["scenario"] == "baseline"), None)
    fair = None
    if base and base["p5"] is not None and base["p95"] is not None:
        bw = base["p95"] - base["p5"]
        rw = r_hi - r_lo
        fair = {
            "note": ("Like-for-like: the baseline scenario carries no crisis "
                     "assumption, so this comparison isolates the width "
                     "disagreement from the regime disagreement."),
            "baseline_90pct_width_usd": round(bw, 2),
            "regression_95pct_width_usd": round(rw, 2),
            "ratio": round(bw / rw, 2) if rw else None,
            "caveat": ("Not a strict like-for-like either: p5-p95 covers 90% "
                       "of the scenario distribution while the regression "
                       "band covers 95%, so the regression interval is being "
                       "flattered here and the real gap is wider than the "
                       "ratio shows."),
        }
    return {
        "baseline_comparison": fair,
        "basis": "scenario simulation (regime-specific), NOT this regression",
        "scenarios": rows,
        "scenario_span_95": [round(lo_all, 2), round(hi_all, 2)],
        "regression_interval_95": [round(r_lo, 2), round(r_hi, 2)],
        "upside_not_covered_usd": round(max(0.0, hi_all - r_hi), 2),
        "downside_not_covered_usd": round(max(0.0, r_lo - lo_all), 2),
        "scenarios_whose_p95_exceeds_the_regression_interval": outside,
        "reading": (
            "The regression interval is estimated from residuals of a sample "
            "that is 98.3% free of this regime, so it understates how wide "
            "the current distribution is. Where these disagree, the scenarios "
            "describe the regime and the regression does not."
        ),
    }


# Interval width used a single residual sd for every state of the world. That
# is wrong in a way that average coverage hides: measured out of sample on an
# expanding window, the fixed band covered 99.3% of outcomes in the calmest
# quarter of markets and only 92.1% in the wildest, while its width barely
# moved (46.8% to 51.9%) across a 4.4x range of realized volatility. It was
# claiming the same uncertainty at 21.6% vol as at 95.9% vol.
#
# Conditioning the width on realized volatility is well founded here, and was
# checked against the stress tests that the inventory-magnitude finding failed:
#
#     vol_20d -> |residual|    Spearman +0.2077  t +6.01  p 2.9e-09
#     excluding 2020 and 2026           +0.1795           p 1.6e-06
#     current regime 2025-2027          +0.2504           p 1.3e-02
#
# Residual sd by volatility quartile: 7.29%, 10.94%, 13.10%, 22.14% — monotonic,
# a 3.04x spread. See docs note in the artifact's interval_basis field.
VOL_FEATURE = "vol_20d"
_ABS_TO_SD = float(np.sqrt(np.pi / 2))   # E|X| = sd*sqrt(2/pi) for a normal


def _conditional_sd(resid: np.ndarray, vol_train: np.ndarray,
                    vol_now: float, fallback: float) -> tuple[float, dict]:
    """Residual sd expected at today's volatility.

    Fitted as |residual| ~ a + b*vol and rescaled to an sd. Linear rather than
    anything cleverer on purpose: the relationship is being used to set a band
    width, and a flexible fit would start chasing the same crisis observations
    that made the inventory-magnitude finding look real.
    """
    try:
        A = np.column_stack([np.ones(len(vol_train)), vol_train])
        coef, *_ = np.linalg.lstsq(A, np.abs(resid), rcond=None)
        sd = float((coef[0] + coef[1] * vol_now) * _ABS_TO_SD)
        if not np.isfinite(sd) or sd <= 0:
            return fallback, {"used": False, "reason": "scale model degenerate"}
        # Never let the model claim more precision than the unconditional fit
        # by more than a factor of 3, or less by more than 3 - a guard against
        # extrapolating the line beyond the volatility range it was fitted on.
        lo, hi = fallback / 3.0, fallback * 3.0
        clamped = min(max(sd, lo), hi)
        return clamped, {
            "used": True,
            "intercept": round(float(coef[0]), 5),
            "slope_on_vol": round(float(coef[1]), 5),
            "raw_sd": round(sd, 4),
            "clamped": bool(abs(clamped - sd) > 1e-9),
            "clamp_bounds": [round(lo, 4), round(hi, 4)],
        }
    except Exception as exc:                               # noqa: BLE001
        return fallback, {"used": False, "reason": f"{type(exc).__name__}"}


PRIMARY_TARGET = "fwd_ret_4w"


class ForecastEngine(Engine):
    name = "forecast"
    version = "1.0"
    output_name = "price_forecast"

    def execute(
        self, inputs: dict[str, Any], warnings: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        panel = build_weekly_panel().dropna(
            subset=FEATURES + list(HORIZONS))
        n = len(panel)

        # standardize features for comparable coefficients
        X = panel[FEATURES].to_numpy(dtype=float)
        mu, sd = X.mean(axis=0), X.std(axis=0)
        Xs = (X - mu) / sd
        A = np.column_stack([np.ones(n), Xs])

        # current feature values (freshest available from published data)
        surprise = pd.read_csv(DATA_DIR / "inventory_surprise.csv",
                               parse_dates=["period"])
        latest_z = float(surprise.dropna(subset=["surprise_z"])
                         .iloc[-1]["surprise_z"])
        momo_art = json.loads((DATA_DIR / "price_momentum.json").read_text())
        m = momo_art["data"]
        current = np.array([latest_z, m["return_5d"],
                            m["volatility_20d_annualized"]])
        current_s = (current - mu) / sd
        last_close = m["last_close"]

        horizons: dict[str, dict[str, Any]] = {}
        for target, days in HORIZONS.items():
            y = panel[target].to_numpy(dtype=float)
            beta, *_ = np.linalg.lstsq(A, y, rcond=None)
            resid = y - A @ beta
            r2 = 1.0 - float((resid ** 2).sum()) / \
                float(((y - y.mean()) ** 2).sum())
            resid_sd = float(resid.std())
            exp_ret = float(beta[0] + current_s @ beta[1:])

            vol_train = panel[VOL_FEATURE].to_numpy(dtype=float)
            # BUG FIXED HERE. This first read panel[VOL_FEATURE].iloc[-1] —
            # the last row of the TRAINING panel, dated weeks behind — instead
            # of today's realized volatility. Conditioning a live interval on a
            # six-week-old volatility reading defeats the whole point of
            # conditioning it. `current` holds the live feature vector.
            vol_now = float(current[FEATURES.index(VOL_FEATURE)])
            cond_sd, scale_info = _conditional_sd(
                resid, vol_train, vol_now, resid_sd)
            scale_info.update({
                "current_vol_20d": round(vol_now, 4),
                "vol_percentile": round(
                    100.0 * float((vol_train <= vol_now).mean()), 1),
                "unconditional_sd": round(resid_sd, 4),
                "conditional_sd": round(cond_sd, 4),
                "width_vs_fixed": round(cond_sd / resid_sd, 3) if resid_sd else None,
            })

            horizons[target] = {
                "days": days,
                "expected_return": round(exp_ret, 4),
                "point_forecast": round(last_close * (1 + exp_ret), 2),
                "interval_68": [
                    round(last_close * (1 + exp_ret - cond_sd), 2),
                    round(last_close * (1 + exp_ret + cond_sd), 2)],
                "interval_95": [
                    round(last_close * (1 + exp_ret - 2 * cond_sd), 2),
                    round(last_close * (1 + exp_ret + 2 * cond_sd), 2)],
                "interval_95_fixed_sd": [
                    round(last_close * (1 + exp_ret - 2 * resid_sd), 2),
                    round(last_close * (1 + exp_ret + 2 * resid_sd), 2)],
                "interval_basis": scale_info,
                "r_squared": round(r2, 4),
                "residual_sd": round(resid_sd, 4),
                "residual_sd_conditional": round(cond_sd, 4),
                "coefficients": {
                    f: round(float(b), 5)
                    for f, b in zip(FEATURES, beta[1:])
                },
                "intercept": round(float(beta[0]), 5),
            }

        primary = horizons[PRIMARY_TARGET]

        # Load the scenario simulation so the regime blind spot can be SIZED
        # rather than merely declared. Absent is fine — it just means the
        # comparison cannot be shown this run.
        sim = None
        sim_path = DATA_DIR / "simulation_results.json"
        if sim_path.exists():
            try:
                sim = json.loads(sim_path.read_text())
                if sim.get("status") != "success":
                    sim = None
            except Exception:                              # noqa: BLE001
                sim = None

        regime = _regime_context(sim, primary["interval_95"])

        warnings.append(
            "Model estimated on 2011-2026 data WITHOUT a geopolitical "
            "feature — the active Hormuz closure regime is outside the "
            "estimation sample. Treat the point forecast as a fundamentals "
            "baseline, not a regime-aware prediction. A geopolitical "
            "regressor was tried and measured: not estimable (14 of 802 "
            "weeks, 3 distinct values, t=-0.59) — see "
            "model.geopolitical_feature."
        )
        if regime and regime["upside_not_covered_usd"] > 0:
            warnings.append(
                f"The 95% interval tops out at "
                f"${regime['regression_interval_95'][1]:,.2f} while the "
                f"platform's own scenarios reach "
                f"${regime['scenario_span_95'][1]:,.2f} — "
                f"${regime['upside_not_covered_usd']:,.2f} of modelled upside "
                f"sits outside this interval. Scenarios exceeding it: "
                f"{', '.join(regime['scenarios_whose_p95_exceeds_the_regression_interval'])}."
            )
        if m["staleness_days"] > 5:
            warnings.append(
                f"Anchor price is {m['staleness_days']}d old "
                f"(${last_close:.2f}); intervals shift with the live price."
            )

        # top-level fields mirror the primary horizon so downstream
        # consumers (strategy, API clients) keep a stable flat schema
        data = {
            "as_of": date.today().isoformat(),
            "horizon_days": primary["days"],
            "anchor_price": last_close,
            "anchor_date": m["last_date"],
            "expected_return_4w": primary["expected_return"],
            "point_forecast": primary["point_forecast"],
            "interval_68": primary["interval_68"],
            "interval_95": primary["interval_95"],
            "horizons": horizons,
            # Structural, not a prose warning: a reader or a downstream
            # consumer can branch on this rather than parsing English.
            "regime_aware": False,
            "regime_context": regime,
            "model": {
                "type": "OLS, standardized features, per-horizon fits "
                        "(fundamentals only — no geopolitical term)",
                "geopolitical_feature": GEO_FEATURE_DIAGNOSTIC,
                "n_weeks": n,
                "r_squared": primary["r_squared"],
                "residual_sd_4w": primary["residual_sd"],
                "intercept": primary["intercept"],
                "coefficients": primary["coefficients"],
                "current_features": {
                    f: round(float(v), 4) for f, v in zip(FEATURES, current)
                },
            },
        }
        evidence = [
            f"feature panel {n} weeks; R²={primary['r_squared']:.3f}; "
            f"residual σ(4w)={primary['residual_sd']:.3f}",
            "data/backtest_report.json validates the inventory feature "
            "(IC +0.13 at 1w)",
        ]
        return data, evidence

    def verify_output(self, data: dict[str, Any]) -> None:
        super().verify_output(data)
        if data["point_forecast"] <= 0:
            raise ValueError("Forecast price must be positive.")
        lo, hi = data["interval_95"]
        if not lo <= data["point_forecast"] <= hi:
            raise ValueError("Point forecast outside its own 95% interval.")


def main() -> None:
    result = ForecastEngine().run()
    if not result.ok:
        raise SystemExit(f"Engine failed: {result.error}")

    d = result.data
    mdl = d["model"]
    print("WTI Forecast — 4-week fundamentals baseline")
    print("=" * 60)
    print(f"  Anchor: ${d['anchor_price']:.2f} ({d['anchor_date']})")
    print(f"  Expected 4w return: {d['expected_return_4w']:+.2%}")
    print(f"  Point:  ${d['point_forecast']:.2f}")
    print(f"  68%:    ${d['interval_68'][0]:.2f} – ${d['interval_68'][1]:.2f}")
    print(f"  95%:    ${d['interval_95'][0]:.2f} – ${d['interval_95'][1]:.2f}")
    print(f"\n  Model: {mdl['type']} | n={mdl['n_weeks']} "
          f"| R²={mdl['r_squared']:.3f}")
    for f, b in mdl["coefficients"].items():
        print(f"    {f:<14} {b:+.5f} (current {mdl['current_features'][f]})")
    for w in result.warnings:
        print(f"  ⚠ {w}")
    print(f"\n  Published → data/price_forecast.json")


if __name__ == "__main__":
    main()
