"""
Automatic discovery of terminal data layers.

Drop a .py file in this folder that defines a Layer subclass and it shows
up in the terminal's Layers menu on the next restart. Nothing else needs
editing. A module that fails to import is reported as a broken layer
rather than taking the terminal down with it.
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from .base import (  # noqa: F401 - re-exported for layer authors
    HEALTH_FAILED,
    HEALTH_OK,
    HEALTH_STALE,
    Layer,
    LayerResult,
    utc_now_iso,
)

_PACKAGE_DIR = Path(__file__).resolve().parent

#: Modules that failed to import, as {module_name: error}. Surfaced in the UI.
import_errors: dict[str, str] = {}


def discover() -> list[Layer]:
    """Instantiate every Layer subclass found in this folder, sorted by name."""
    import_errors.clear()
    found: list[Layer] = []

    for info in pkgutil.iter_modules([str(_PACKAGE_DIR)]):
        if info.name.startswith("_") or info.name == "base":
            continue
        try:
            module = importlib.import_module(f"{__name__}.{info.name}")
        except Exception as exc:  # noqa: BLE001 - one bad layer must not break the rest
            import_errors[info.name] = f"{type(exc).__name__}: {exc}"
            continue

        for attr in vars(module).values():
            if (
                isinstance(attr, type)
                and issubclass(attr, Layer)
                and attr is not Layer
                and attr.__module__ == module.__name__
            ):
                try:
                    found.append(attr())
                except Exception as exc:  # noqa: BLE001
                    import_errors[info.name] = (
                        f"could not instantiate {attr.__name__}: {exc}"
                    )

    found.sort(key=lambda layer: layer.name.lower())
    return found
