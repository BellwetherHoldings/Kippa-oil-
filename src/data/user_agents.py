"""Per-host User-Agent policy, because two sources want opposite things.

MEASURED 2026-12-27, every cell from a real request:

    host                            no override   "Mozilla/5.0"
    ---------------------------------------------------------------
    www.eia.gov                         200            403
    query1.finance.yahoo.com            429            200
    publicreporting.cftc.gov            200            200
    phidiaspropfirm.com                 200            200

EIA began refusing "Mozilla/5.0" and that broke every fresh clone: the first
data_pull failed, no wti_prices.csv or crude_inventories.csv was ever
written, and the terminal ran its composite on four of seven components while
showing three "not found" warnings. Yahoo is the exact opposite — it serves
"Mozilla/5.0" and rate-limits both the honest library name AND a full Chrome
string, so this is not a "be honest and it works" story in either direction.

The first fix here stripped the header from all six call sites at once. That
repaired EIA and broke Yahoo, which is why the policy now lives in one table
instead of six scattered literals: a blanket answer is wrong when the hosts
disagree.

WHERE NO OVERRIDE IS NEEDED, NONE IS SENT. The library's own name is accurate
and accepted by three of the four hosts. Only Yahoo gets a different string,
and only because it refuses every truthful one.
"""

from __future__ import annotations

from urllib.parse import urlparse

# Hosts that refuse the HTTP library's own identity and need something else.
# Keep this as short as the evidence allows; add only with a measured 4xx/429.
_REQUIRES_BROWSER_UA = {
    "query1.finance.yahoo.com":
        "rate-limits python-requests AND a full Chrome string; serves this",
    "query2.finance.yahoo.com": "same service, same behaviour",
}
_BROWSER_UA = "Mozilla/5.0"


def headers_for(url: str) -> dict[str, str]:
    """Headers for a URL: usually empty, so the library sends its real name."""
    host = (urlparse(url).hostname or "").lower()
    if host in _REQUIRES_BROWSER_UA:
        return {"User-Agent": _BROWSER_UA}
    return {}


def why(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower()
    return _REQUIRES_BROWSER_UA.get(host)
