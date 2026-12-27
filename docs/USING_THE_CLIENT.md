# Reading the platform from your own code

One page. The client has two transports behind one interface.

## The short version

```python
from src.sdk import PlatformClient

c = PlatformClient.local()        # no keys, no server, works right now
r = c.signal()
print(r.payload["composite_score"], "as of", r.as_of, f"({r.stale_days()}d old)")
```

## Why `local` is the default

**The HTTP API currently serves nothing.** `PLATFORM_API_KEYS` is not set, so
every `/api/v1` request returns 503. The published artifacts in `data/` are
the platform's actual output — the API is a view onto them — so reading them
directly is the honest default, not a workaround.

If you switch the API on later, **no calling code changes**:

```python
c = PlatformClient.http("http://127.0.0.1:8000", api_key="...")
```

Everything below behaves identically either way.

## What you get back

```python
r = c.get("forecast")
r.payload       # the artifact's data
r.as_of         # the date it describes
r.stale_days()  # how old that is, today
r.warnings      # what the engine said about its own output
r.source        # "local:price_forecast.json" or "http://..."
```

`as_of` is never omitted. A number without its date invites being read as
current, and this platform has made that mistake for real.

## Several at once

```python
s = c.snapshot(["signal", "risk", "confidence"])
if not s["complete"]:
    print("missing:", s["failed"])    # recorded, never silently dropped
```

A failed resource is reported, not skipped. A partial snapshot that looks
complete is the defect this platform spent a day removing from four engines.

## Errors you will actually hit

| Exception | Means |
|---|---|
| `ResourceNotFound` | unknown name, or the artifact has not been published yet — run the pipeline |
| `ApiError` ("did not succeed") | the engine's last run failed; its data is refused rather than served |
| `Unauthorized` | missing key, or a readonly key on an admin resource |
| `RateLimited` | over 60 requests a minute |
| `ApiError` (503) | the API has no keys configured — use `PlatformClient.local()` |

## Keys

The key is sent in `X-API-Key` and never appears in a `repr`, an exception
message or the audit log. It **is** visible in `vars(transport)`, and always
will be — the object has to hold it to send it. Keys belong in `.env`, which
is gitignored.

## The 25 resources

```python
c.resources()
```

Five are admin-only: `monitoring`, `observability`, `automation`, `security`,
`deployment`.
