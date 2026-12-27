"""Client for the Oil Intelligence Platform.

Roadmap item `sdk-clients`. One thing has to be said plainly before anything
else: AS OF 2026-12-27 THE HTTP API SERVES NOTHING. PLATFORM_API_KEYS is not
configured, so every request to /api/v1 returns 503, and the owner has said
the terminal is the product and the bot integration is not wanted. A client
for an API nobody runs would be dead code.

So this client has TWO TRANSPORTS BEHIND ONE INTERFACE:

    LocalTransport  reads the published artifacts in data/ directly. Needs no
                    keys, no server and no network. WORKS TODAY.
    HttpTransport   speaks to /api/v1 with an X-API-Key. Useful the day the
                    API is switched on, and not before.

That is not hedging. The artifacts are the platform's actual output — the API
is a view onto them — so the local transport is the honest default, and the
HTTP one exists so that turning the API on requires no change to calling code.

A second reason this is worth having even while the API is dark: writing a
client forces the API's contract to be pinned. The envelope shape, the error
codes, the readonly/admin split and the rate limit are now asserted by tests
rather than merely implemented.
"""

from .client import (
    ApiError,
    HttpTransport,
    LocalTransport,
    PlatformClient,
    ResourceNotFound,
    Unauthorized,
)

__all__ = ["PlatformClient", "LocalTransport", "HttpTransport", "ApiError",
           "ResourceNotFound", "Unauthorized"]
