"""
Data-layer contract for the Kippa terminal.

A layer is one small file in this folder. It is discovered automatically —
adding one never means editing the terminal screen. See
docs/ADDING_A_LAYER.md.

Every layer declares what it is, where its data came from, how old that
data is, how often to refresh, and how it draws. A layer that fails or
goes stale reports that on itself; the rest of the screen keeps working.

Honesty rules this contract enforces (docs/001 invariants 2, 5, 6):
  - as_of is REQUIRED on every payload. No date, no display.
  - A layer never interpolates or back-fills. Gaps stay gaps.
  - A layer that cannot source a value returns None, never a guess.
"""

from __future__ import annotations

import traceback
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Literal

#: How a layer draws itself on the terminal.
#:   "price_line"    — a line plotted on the price chart
#:   "price_markers" — vertical markers/flags on the price chart
#:   "panel"         — its own panel in the panel grid
Render = Literal["price_line", "price_markers", "panel"]

HEALTH_OK = "ok"
HEALTH_STALE = "stale"
HEALTH_FAILED = "failed"


@dataclass
class LayerResult:
    """What a layer hands back. Always carries its own date and health."""

    as_of: str | None
    points: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    health: str = HEALTH_OK
    message: str = ""
    units: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def age_days(self) -> int | None:
        if not self.as_of:
            return None
        for fmt in ("%Y-%m-%d", "%Y-%m"):
            try:
                d = datetime.strptime(self.as_of, fmt).date()
                return (date.today() - d).days
            except ValueError:
                continue
        return None


class Layer(ABC):
    """Base class for every terminal data layer."""

    #: Short name shown on the screen. Plain words, no jargon.
    name: str = "unnamed layer"
    #: Where the numbers come from, named so a human can go check.
    source: str = "unspecified"
    #: How often it is worth refetching, in minutes.
    refresh_minutes: int = 1440
    #: How it draws.
    render: Render = "panel"
    #: Past this age the layer reports itself stale rather than fresh.
    stale_after_days: int = 45
    #: One sentence in plain words: what this layer means.
    help_text: str = ""
    #: Set False to keep a layer installed but off by default.
    enabled_by_default: bool = True

    @abstractmethod
    def load(self) -> LayerResult:
        """Produce the layer's data. Raising is allowed — safe_load catches it."""

    def safe_load(self) -> LayerResult:
        """Never raises. A broken layer degrades to a message on itself."""
        try:
            result = self.load()
        except Exception as exc:  # noqa: BLE001 - isolation is the point
            return LayerResult(
                as_of=None,
                health=HEALTH_FAILED,
                message=f"{type(exc).__name__}: {exc}",
                summary="This layer could not load.",
                extra={"traceback": traceback.format_exc(limit=3)},
            )

        if result.as_of is None and result.health == HEALTH_OK:
            result.health = HEALTH_FAILED
            result.message = "Layer returned no date for its data."
            return result

        age = result.age_days()
        if age is not None and age > self.stale_after_days:
            result.health = HEALTH_STALE
            result.message = (
                f"Newest data is {age} days old "
                f"(stale past {self.stale_after_days})."
            )
        return result

    def describe(self) -> dict[str, Any]:
        return {
            "key": self.key(),
            "name": self.name,
            "source": self.source,
            "refresh_minutes": self.refresh_minutes,
            "render": self.render,
            "help_text": self.help_text,
            "enabled_by_default": self.enabled_by_default,
        }

    @classmethod
    def key(cls) -> str:
        return cls.__module__.rsplit(".", 1)[-1]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
