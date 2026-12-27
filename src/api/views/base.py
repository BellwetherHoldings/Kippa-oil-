"""The domain-view contract.

A view is ONE FILE that makes a published artifact explorable. The main
screen never learns about it: `discover()` finds it, the nav lists it, and
clicking it renders whatever the view returns.

This is deliberately the same shape as src/api/layers/base.py, one level up.
A layer decorates the price chart; a view is a place you can stand and look
at a whole domain. Both are self-describing so that adding one is a file,
not an edit.

The honesty rules are structural, not advisory:

  * `as_of` is required. A view that cannot date its data is marked failed
    and is not drawn. No date, no number.
  * `safe_detail()` never raises. One broken domain must not take the
    screen down with it.
  * Nothing here recomputes a score. A view reads what an engine published
    and explains it. If a number looks wrong, the engine is wrong, and the
    view must not quietly paper over it.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

DATA_DIR = Path(__file__).resolve().parents[3] / "data"

HEALTH_OK = "ok"
HEALTH_STALE = "stale"
HEALTH_FAILED = "failed"

Tone = Literal["good", "bad", "warn", "neutral"]


@dataclass
class Metric:
    """One row in a domain's table.

    `tone` must never be the only carrier of meaning: the UI pairs it with a
    word and a symbol, because colour alone fails for a colour-blind reader
    and in print.
    """
    label: str
    value: Any
    as_of: str | None = None
    units: str = ""
    context: str = ""          # plain words: what this number means
    tone: Tone = "neutral"
    extreme: str = ""          # e.g. "100th percentile of 3 years"


@dataclass
class ViewDetail:
    as_of: str | None
    headline: str = ""              # the one number a person came for
    headline_label: str = ""
    level: str = ""                 # low / elevated / high ...
    summary: str = ""               # one plain sentence
    metrics: list[Metric] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)      # caveats, contradictions
    markers: list[dict] = field(default_factory=list)   # dated chart events
    series: list[dict] = field(default_factory=list)    # {date, value}
    series_label: str = ""
    health: str = HEALTH_OK
    message: str = ""

    def age_days(self) -> int | None:
        if not self.as_of:
            return None
        try:
            d = datetime.fromisoformat(str(self.as_of).replace("Z", "+00:00")).date()
        except ValueError:
            try:
                d = date.fromisoformat(str(self.as_of)[:10])
            except ValueError:
                return None
        return (date.today() - d).days


class View(ABC):
    """Subclass, set the class attributes, implement detail(). That is all."""

    title: str = ""
    subtitle: str = ""
    doc: str = ""                   # the governing document, e.g. "020"
    artifact: str = ""              # published JSON under data/
    # Some views read a persisted series rather than a published artifact
    # (the history view reads a CSV). Provenance is still mandatory — the
    # contract requires `artifact` OR `source_file` — but it must not be
    # satisfied by naming a JSON file that does not exist.
    source_file: str = ""           # e.g. "artifact_history.csv"
    help_text: str = ""
    stale_after_days: int = 45
    order: int = 100                # nav position; lower sorts first

    @classmethod
    def key(cls) -> str:
        return cls.__module__.rsplit(".", 1)[-1]

    # -- helpers every view wants -------------------------------------
    def load_artifact(self, name: str | None = None) -> dict | None:
        """Read a published artifact. Returns None when it is absent.

        Absent must stay absent. Returning {} here would let a view render a
        confident zero for a number nobody measured.
        """
        path = DATA_DIR / f"{name or self.artifact}.json"
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text())
        except (ValueError, OSError):
            return None
        return raw.get("data", raw) if isinstance(raw, dict) else None

    @abstractmethod
    def detail(self) -> ViewDetail:
        ...

    def safe_detail(self) -> ViewDetail:
        try:
            d = self.detail()
        except Exception as exc:                      # noqa: BLE001
            return ViewDetail(as_of=None, health=HEALTH_FAILED,
                              message=f"{type(exc).__name__}: {exc}")
        if d.as_of is None and d.health == HEALTH_OK:
            d.health = HEALTH_FAILED
            d.message = "This view returned no date for its data."
            return d
        age = d.age_days()
        if age is not None and age > self.stale_after_days and d.health == HEALTH_OK:
            d.health = HEALTH_STALE
            d.message = f"Last updated {age} days ago."
        return d

    def describe(self) -> dict:
        return {"key": self.key(), "title": self.title, "subtitle": self.subtitle,
                "doc": self.doc, "artifact": self.artifact,
                "source_file": self.source_file,
                "help": self.help_text, "order": self.order}
