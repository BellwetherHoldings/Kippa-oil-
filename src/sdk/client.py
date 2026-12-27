"""Two transports, one interface. See src/sdk/__init__.py for why."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

_REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = _REPO_ROOT / "data"


class ApiError(RuntimeError):
    """Base for every client failure."""


class ResourceNotFound(ApiError):
    pass


class Unauthorized(ApiError):
    pass


class RateLimited(ApiError):
    pass


@dataclass
class Result:
    """One resource, with the provenance needed to judge it.

    `as_of` and `stale_days` are carried deliberately. Every lesson from this
    platform's own history says a number without its date invites being read
    as current, so the client refuses to hand back a bare value.
    """
    resource: str
    payload: dict[str, Any]
    as_of: str | None
    warnings: list[str] = field(default_factory=list)
    source: str = ""
    request_id: str | None = None

    def stale_days(self, today: str | None = None) -> int | None:
        if not self.as_of:
            return None
        from datetime import date
        try:
            ref = date.fromisoformat(today) if today else date.today()
            return (ref - date.fromisoformat(self.as_of[:10])).days
        except ValueError:
            return None


class Transport(Protocol):
    def fetch(self, resource: str) -> Result: ...
    def resources(self) -> list[str]: ...


class LocalTransport:
    """Reads published artifacts. No server, no keys, no network."""

    name = "local"

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR

    def _map(self) -> dict[str, str]:
        from src.api.app import RESOURCES
        return dict(RESOURCES)

    def resources(self) -> list[str]:
        return sorted(self._map())

    def fetch(self, resource: str) -> Result:
        mapping = self._map()
        if resource not in mapping:
            raise ResourceNotFound(
                f"Unknown resource {resource!r}. Known: "
                f"{', '.join(sorted(mapping))}")
        path = self.data_dir / f"{mapping[resource]}.json"
        if not path.exists():
            raise ResourceNotFound(
                f"{resource!r} maps to {path.name}, which has not been "
                f"published yet — run the pipeline first")
        raw = json.loads(path.read_text())
        if raw.get("status") != "success":
            raise ApiError(
                f"{resource!r} last run did not succeed "
                f"(status={raw.get('status')!r}); refusing to return its data")
        data = raw.get("data") or {}
        return Result(resource=resource, payload=data,
                      as_of=data.get("as_of"),
                      warnings=list(raw.get("warnings") or []),
                      source=f"local:{path.name}")


class HttpTransport:
    """Speaks to /api/v1. Requires a key the platform owner has configured."""

    name = "http"

    def __init__(self, base_url: str = "http://127.0.0.1:8000",
                 api_key: str | None = None, timeout: int = 20,
                 session: Any = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._session = session          # injectable for tests

    def _get(self, path: str) -> tuple[int, dict[str, Any]]:
        if self._session is not None:
            r = self._session.get(path, headers=self._headers())
            return r.status_code, r.json()
        import requests
        r = requests.get(f"{self.base_url}{path}", headers=self._headers(),
                         timeout=self.timeout)
        return r.status_code, r.json()

    def _headers(self) -> dict[str, str]:
        # The key is sent, never logged and never echoed into an exception.
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def __repr__(self) -> str:
        """Redacted explicitly rather than by luck.

        A plain class already hides attributes from the default repr, but that
        protection disappears the moment someone makes this a dataclass or
        prints vars(). Stating it here means a key cannot reach a log, a
        traceback frame dump or a debugger transcript by accident.
        """
        return (f"HttpTransport(base_url={self.base_url!r}, "
                f"api_key={'<set:redacted>' if self.api_key else None})")

    # WHAT THIS DOES NOT PROTECT. vars(transport) and transport.__dict__ still
    # expose the key, and they always will: the object has to hold it in order
    # to send it, and anything running in the same process can read process
    # memory regardless. Hiding it in a closure would be theatre. What IS
    # guaranteed is narrower and worth having: the key never reaches a repr, an
    # exception message, or the audit log.

    def _check(self, code: int, body: dict[str, Any]) -> None:
        if code == 200 and body.get("status") == "ok":
            return
        err = body.get("error") or {}
        msg = err.get("message", f"HTTP {code}")
        ecode = err.get("code", "")
        if code == 404 or ecode == "NOT_FOUND":
            raise ResourceNotFound(msg)
        if code in (401, 403):
            raise Unauthorized(msg)
        if code == 429:
            raise RateLimited(msg)
        if code == 503:
            raise ApiError(
                f"{msg} — the API refuses all data requests until "
                f"PLATFORM_API_KEYS is configured. The local transport needs "
                f"no keys.")
        raise ApiError(f"{ecode or code}: {msg}")

    def resources(self) -> list[str]:
        code, body = self._get("/api/v1/resources")
        self._check(code, body)
        return list((body.get("payload") or {}).get("resources") or [])

    def fetch(self, resource: str) -> Result:
        code, body = self._get(f"/api/v1/{resource}")
        self._check(code, body)
        payload = body.get("payload") or {}
        data = payload.get("data", payload)
        return Result(resource=resource, payload=data,
                      as_of=(data or {}).get("as_of"),
                      warnings=list(payload.get("warnings") or []),
                      source=f"http:{self.base_url}",
                      request_id=body.get("request_id"))


class PlatformClient:
    """The interface. Defaults to local because the API serves nothing yet."""

    def __init__(self, transport: Transport | None = None) -> None:
        self.transport = transport or LocalTransport()

    @classmethod
    def local(cls, data_dir: Path | None = None) -> "PlatformClient":
        return cls(LocalTransport(data_dir))

    @classmethod
    def http(cls, base_url: str = "http://127.0.0.1:8000",
             api_key: str | None = None, **kw: Any) -> "PlatformClient":
        return cls(HttpTransport(base_url, api_key, **kw))

    # -- reads -------------------------------------------------------------
    def resources(self) -> list[str]:
        return self.transport.resources()

    def get(self, resource: str) -> Result:
        return self.transport.fetch(resource)

    def signal(self) -> Result:
        return self.get("signal")

    def risk(self) -> Result:
        return self.get("risk")

    def confidence(self) -> Result:
        return self.get("confidence")

    def forecast(self) -> Result:
        return self.get("forecast")

    # -- convenience that stays honest -------------------------------------
    def snapshot(self, resources: list[str] | None = None
                 ) -> dict[str, Any]:
        """Several resources at once.

        A failed resource is RECORDED, not dropped. Dropping it would make a
        partial snapshot look complete, which is the defect this platform
        spent 2026-12-27 removing from four engines.
        """
        names = resources or ["signal", "risk", "confidence", "forecast"]
        out: dict[str, Any] = {"resources": {}, "failed": {}}
        for n in names:
            try:
                r = self.get(n)
                out["resources"][n] = {
                    "payload": r.payload, "as_of": r.as_of,
                    "stale_days": r.stale_days(), "warnings": r.warnings,
                }
            except ApiError as exc:
                out["failed"][n] = str(exc)
        out["complete"] = not out["failed"]
        out["transport"] = getattr(self.transport, "name", "?")
        return out
