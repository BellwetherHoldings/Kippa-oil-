"""Auto-discovery for domain views. Drop a file in, restart, it is there."""

from __future__ import annotations

import importlib
import inspect
import pkgutil

from .base import (DATA_DIR, HEALTH_FAILED, HEALTH_OK, HEALTH_STALE,  # noqa: F401
                   Metric, View, ViewDetail)

import_errors: dict[str, str] = {}


def discover() -> list[View]:
    """Every View subclass in this package, ordered for the nav.

    A module that will not import is recorded in `import_errors` and skipped.
    One malformed file must not cost the user the whole screen.
    """
    found: list[View] = []
    import_errors.clear()
    for mod in pkgutil.iter_modules(__path__):
        if mod.name.startswith("_") or mod.name == "base":
            continue
        try:
            m = importlib.import_module(f"{__name__}.{mod.name}")
        except Exception as exc:                      # noqa: BLE001
            import_errors[mod.name] = f"{type(exc).__name__}: {exc}"
            continue
        for _, obj in inspect.getmembers(m, inspect.isclass):
            if (issubclass(obj, View) and obj is not View
                    and obj.__module__ == m.__name__):
                found.append(obj())
    found.sort(key=lambda v: (v.order, v.title))
    return found


def get(key: str) -> View | None:
    return next((v for v in discover() if v.key() == key), None)
