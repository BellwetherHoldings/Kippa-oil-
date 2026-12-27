"""Watch for registry staleness, and surface news leads. Never write either.

Roadmap item `news-ingestion`. It exists to remove the CAUSE of this
platform's worst published error: on 2026-12-26 the Strait of Hormuz — closed,
severity 10, roughly a third of seaborne oil trade — scored ZERO because its
evidence had aged past a gate, and zero rendered to the reader as calm. The
age decay added on 2026-12-27 softened the consequence. Nothing yet addressed
the cause, which is that evidence goes stale silently and no one is told.

THIS MODULE NEVER WRITES TO events.json. That is the single most important
property here and it is tested. The registry is hand-curated and
source-validated: every value carries a publisher, a publication date and a
claim that quotes its source, and the rubric rejects a date in the future. An
automated feed given write access would eventually overwrite well-sourced
evidence with something weaker — which is exactly the mistake made BY HAND
earlier in this session, when a two-month-old US import series was nearly used
to overrule a Kpler reading two months newer. Doc 001 invariant 8: human
oversight must remain available for critical decisions. Curating the registry
is such a decision.

TWO HALVES, DELIBERATELY SEPARATE, BECAUSE THEY ARE NOT EQUALLY RELIABLE.

  staleness_report()  No network. Deterministic. Compares each event's newest
                      dated source against the decay thresholds the rubric
                      actually uses. This is the half that would have caught
                      Hormuz, and it works whether or not any news source is
                      reachable.

  discover()          Best effort. Queries GDELT and RSS for coverage bearing
                      on tracked events. Produces LEADS, not evidence.

A GDELT RESULT IS NOT A CLAIM. The API returns url, title, seendate, domain
and language — no article body. The rubric requires a `claim` that quotes or
closely paraphrases the source, so a headline cannot satisfy it. Leads are
labelled as requiring a human to open the article. Results are also
multilingual and include unranked domains, so publishers the registry already
relies on are separated from the rest rather than blended.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[2]
REGISTRY = _HERE / "events.json"
DATA_DIR = _REPO_ROOT / "data"
QUEUE_JSON = DATA_DIR / "news_review_queue.json"

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MIN_INTERVAL_S = 6.0        # documented minimum is 5s; it throttles harder
HTTP_TIMEOUT_S = 25

RSS_FEEDS = {
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "EIA Today in Energy": "https://www.eia.gov/rss/todayinenergy.xml",
}

# Publishers the registry already cites. Not a quality judgement on anyone
# else — a lead from an unrecognised domain is still shown, just not mixed in
# with the sources this registry has actually been built on.
RECOGNISED_DOMAINS = {
    "reuters.com", "apnews.com", "aljazeera.com", "bloomberg.com",
    "lloydslist.com", "kpler.com", "eia.gov", "imf.org", "ft.com",
    "spglobal.com", "argusmedia.com", "tradewindsnews.com", "cnbc.com",
    "investing.com", "wsj.com", "economist.com", "splash247.com",
    "gcaptain.com", "maritime-executive.com", "riviera mm", "upi.com",
}

# Search terms per tracked event. Explicit rather than derived from the id:
# a generated query would silently drift as ids change.
EVENT_QUERIES = {
    "hormuz-closure-2026": '"strait of hormuz"',
    "us-israel-iran-conflict-2026": '"iran" ("strike" OR "ceasefire")',
    "us-iran-qatar-talks-2026": '"iran" "talks"',
    "cpc-black-sea-drone-disruption-2026": '"caspian pipeline consortium"',
    "bab-el-mandeb-houthi-blockade-2026": '"bab el-mandeb" OR "red sea" tanker',
    "russia-refinery-drone-campaign-2026": '"russian refinery" drone',
    "damietta-fsru-strike-2026": '"damietta"',
    "iran-sanctions-waiver-expiry-2026": '"iran sanctions waiver"',
    "uae-iran-trade-severance-2026": '"uae" "iran" trade',
}

# Plain substrings matched against RSS titles and descriptions. Separate from
# EVENT_QUERIES because an RSS feed has no query language — matching is done
# here, over the text that arrives.
EVENT_TERMS = {
    "hormuz-closure-2026": ["hormuz"],
    "us-israel-iran-conflict-2026": ["iran", "iranian"],
    "us-iran-qatar-talks-2026": ["iran talks", "nuclear talks", "qatar"],
    "cpc-black-sea-drone-disruption-2026": ["caspian pipeline", "novorossiysk"],
    "bab-el-mandeb-houthi-blockade-2026": ["bab el-mandeb", "red sea",
                                           "houthi", "djibouti"],
    "russia-refinery-drone-campaign-2026": ["refinery", "russian oil"],
    "damietta-fsru-strike-2026": ["damietta", "fsru"],
    "iran-sanctions-waiver-expiry-2026": ["sanctions waiver", "iran sanctions"],
    "uae-iran-trade-severance-2026": ["uae", "emirates"],
}

_last_gdelt_call = 0.0


# --------------------------------------------------------------- staleness

def _thresholds() -> tuple[int, int]:
    from .severity_rubric import FULL_TRUST_DAYS, MEASUREMENT_HORIZON_DAYS
    return FULL_TRUST_DAYS, MEASUREMENT_HORIZON_DAYS


def _registry() -> dict[str, Any]:
    return json.loads(REGISTRY.read_text())


def staleness_report(today: date | None = None) -> dict[str, Any]:
    """Which tracked events are aging out, and how long is left.

    No network. This is the reliable half: it answers "is the registry going
    stale" from the registry itself, against the thresholds the rubric
    actually applies, so it cannot be wrong about the one thing that matters.
    """
    today = today or date.today()
    full_trust, horizon = _thresholds()
    from .severity_rubric import age_confidence

    rows: list[dict[str, Any]] = []
    for ev in _registry().get("events", []):
        pubs = [r["published"] for r in ev.get("source_refs", [])
                if r.get("published")]
        newest = max(pubs) if pubs else None
        if newest is None:
            rows.append({
                "event": ev["id"], "newest_source": None, "age_days": None,
                "state": "undated",
                "note": ("no dated source_refs at all — this event cannot be "
                         "aged, so it can neither decay nor be trusted"),
                "days_until_horizon": None, "confidence_factor": None,
            })
            continue
        age = (today - date.fromisoformat(newest)).days
        factor = age_confidence(newest, today)
        if age <= full_trust:
            state = "fresh"
        elif age >= horizon:
            state = "past_horizon"
        else:
            state = "decaying"
        rows.append({
            "event": ev["id"], "newest_source": newest, "age_days": age,
            "state": state,
            "confidence_factor": factor,
            "days_until_horizon": max(0, horizon - age),
            "severity": (ev.get("rubric") or {}).get("severity"),
            "chokepoint": ev.get("chokepoint"),
        })

    rows.sort(key=lambda r: (-(r["age_days"] or -1)))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {
        "as_of": today.isoformat(),
        "full_trust_days": full_trust,
        "horizon_days": horizon,
        "counts": counts,
        "needs_attention": [r["event"] for r in rows
                            if r["state"] in ("decaying", "past_horizon",
                                              "undated")],
        "events": rows,
    }


# --------------------------------------------------------------- discovery
#
# MEASURED, NOT ASSUMED. Both sources were tested from this container on
# 2026-12-27:
#
#   Al Jazeera RSS   works. 25 current items, directly relevant, and a
#                    publisher this registry already cites.
#   GDELT API        unreliable HERE. Refuses most requests from this
#                    container's shared egress IP even at a 20-second
#                    interval, well beyond its documented 1-per-5-seconds.
#                    When it did answer, a place-name query returned local
#                    Arabic coverage of street cleaning and taxi fares.
#                    Kept as best effort, never relied upon.
#   EIA RSS          403 to this User-Agent. Recorded as unavailable.
#
# A SOURCE THAT DID NOT ANSWER MUST NOT LOOK LIKE A SOURCE WITH NO NEWS.
# The first version of this file returned [] for both and reported both as
# "no results" — the same unmeasured-reads-as-fine defect removed from four
# engines the day before, reintroduced in the code written to fix a different
# instance of it. Every source now reports its own status.

SOURCE_OK = "ok"
SOURCE_UNAVAILABLE = "unavailable"


def _get(url: str) -> tuple[bytes | None, str | None]:
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "oil-intelligence-platform/1.0"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r:
            return r.read(), None
    except Exception as exc:                               # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def _rss_items(raw: str) -> list[dict[str, str]]:
    out = []
    for block in re.findall(r"<item>(.*?)</item>", raw, re.S):
        def grab(tag: str) -> str:
            m = re.search(rf"<{tag}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{tag}>",
                          block, re.S)
            return (m.group(1).strip() if m else "")
        out.append({"title": grab("title"), "link": grab("link"),
                    "pubdate": grab("pubDate"),
                    "description": re.sub(r"<[^>]+>", " ", grab("description"))})
    return out


def _rss_date(s: str) -> str | None:
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:                                      # noqa: BLE001
        return None


def _matches(text: str, terms: list[str]) -> list[str]:
    low = text.lower()
    return [k for k in terms if k.lower() in low]


def _gdelt(query: str, max_records: int = 10) -> tuple[list[dict], str | None]:
    """One GDELT query. Returns (articles, error). Rate-limited."""
    global _last_gdelt_call
    wait = GDELT_MIN_INTERVAL_S - (time.monotonic() - _last_gdelt_call)
    if wait > 0:
        time.sleep(wait)
    _last_gdelt_call = time.monotonic()

    url = (f"{GDELT}?query={urllib.parse.quote(query + ' sourcelang:english')}"
           f"&mode=artlist&format=json&maxrecords={max_records}&sort=datedesc")
    raw, err = _get(url)
    if raw is None:
        return [], err
    try:
        return json.loads(raw).get("articles", []) or [], None
    except Exception:                                      # noqa: BLE001
        # GDELT answers a throttled request with prose, not JSON. Saying
        # "no articles" here would be a lie about what happened.
        head = raw[:90].decode("utf-8", "replace").strip()
        return [], f"source refused (likely rate limit): {head}"


def _seendate_to_iso(s: str) -> str | None:
    try:
        return datetime.strptime(s[:15], "%Y%m%dT%H%M%S").date().isoformat()
    except Exception:                                      # noqa: BLE001
        return None


def discover(events: list[str] | None = None,
             per_event: int = 10,
             use_gdelt: bool = True) -> dict[str, Any]:
    """Leads bearing on tracked events. Best effort; never raises."""
    targets = events or list(EVENT_QUERIES)
    leads: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}

    # ---- RSS: the half that works ----
    for name, url in RSS_FEEDS.items():
        raw, err = _get(url)
        if raw is None:
            sources[name] = {"status": SOURCE_UNAVAILABLE, "reason": err,
                             "leads": 0}
            continue
        items = _rss_items(raw.decode("utf-8", "replace"))
        found = 0
        for it in items:
            blob = f"{it['title']} {it['description']}"
            for ev in targets:
                terms = EVENT_TERMS.get(ev, [])
                hit = _matches(blob, terms)
                if not hit:
                    continue
                leads.append({
                    "event": ev, "url": it["link"], "title": it["title"],
                    "published": _rss_date(it["pubdate"]),
                    "domain": urllib.parse.urlparse(it["link"]).netloc.lower(),
                    "source": name, "matched_terms": hit,
                    "recognised_publisher": True,
                    "evidence_status": "lead_only_requires_reading_the_article",
                })
                found += 1
        sources[name] = {"status": SOURCE_OK, "items_scanned": len(items),
                         "leads": found}

    # ---- GDELT: best effort, reported honestly ----
    if use_gdelt:
        ok = failed = 0
        errors: dict[str, str] = {}
        for ev in targets:
            q = EVENT_QUERIES.get(ev)
            if not q:
                continue
            arts, err = _gdelt(q, per_event)
            if err:
                failed += 1
                errors[ev] = err
                continue
            ok += 1
            for a in arts:
                dom = (a.get("domain") or "").lower()
                leads.append({
                    "event": ev, "url": a.get("url"), "title": a.get("title"),
                    "published": _seendate_to_iso(a.get("seendate") or ""),
                    "domain": dom, "source": "GDELT",
                    "language": a.get("language"),
                    "recognised_publisher": any(
                        dom.endswith(d) for d in RECOGNISED_DOMAINS),
                    "evidence_status": "lead_only_requires_reading_the_article",
                })
        sources["GDELT"] = {
            "status": SOURCE_OK if ok and not failed else
                      SOURCE_UNAVAILABLE if not ok else "partial",
            "queries_answered": ok, "queries_refused": failed,
            "errors": errors,
            "note": ("Throttles this container's shared egress IP well beyond "
                     "its documented limit; treat absence here as unknown, "
                     "not as absence of news."),
        }

    unanswered = [n for n, s in sources.items()
                  if s["status"] == SOURCE_UNAVAILABLE]
    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": sources,
        "sources_unavailable": unanswered,
        "coverage_is_incomplete": bool(unanswered),
        "leads": sorted(leads, key=lambda l: (l["published"] or ""),
                        reverse=True),
        "recognised_count": sum(1 for l in leads if l["recognised_publisher"]),
        "caveat": ("These are LEADS, never evidence. An RSS title and an "
                   "GDELT record both lack an article body, and the severity "
                   "rubric requires a claim that quotes its source. No lead "
                   "can become registry evidence without a person opening "
                   "the article."),
    }


# ------------------------------------------------------------- the queue

def build_review_queue(today: date | None = None,
                       with_news: bool = True,
                       use_gdelt: bool = False) -> dict[str, Any]:
    """Publish the review queue. Writes data/, never the registry."""
    stale = staleness_report(today)
    news: dict[str, Any] | None = None
    if with_news and stale["needs_attention"]:
        # Only query for events that actually need attention — no reason to
        # spend rate limit on an event refreshed five days ago.
        news = discover(stale["needs_attention"], use_gdelt=use_gdelt)

    out = {
        "as_of": (today or date.today()).isoformat(),
        "staleness": stale,
        "news": news,
        "registry_is_read_only_here": True,
        "how_to_act": (
            "This is a queue, not a change. To act on a lead: open the "
            "article, confirm the claim, then edit "
            "src/intelligence/geopolitical/events.json by hand, adding a "
            "source_refs entry with url, published, publisher and a claim "
            "that quotes the source. Nothing automated may do this."
        ),
    }
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        QUEUE_JSON.write_text(json.dumps(out, indent=2) + "\n")
        out["published_to"] = str(QUEUE_JSON.relative_to(_REPO_ROOT))
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> None:
    import sys
    offline = "--offline" in sys.argv
    q = build_review_queue(with_news=not offline, use_gdelt="--gdelt" in sys.argv)
    s = q["staleness"]
    print("Geopolitical registry — staleness watch")
    print("=" * 56)
    print(f"  as of {s['as_of']}  |  full trust <= {s['full_trust_days']}d  "
          f"|  horizon {s['horizon_days']}d")
    print(f"  {s['counts']}\n")
    for r in s["events"]:
        if r["state"] == "fresh":
            continue
        age = f"{r['age_days']}d" if r["age_days"] is not None else "undated"
        left = (f", {r['days_until_horizon']}d to horizon"
                if r["days_until_horizon"] is not None else "")
        print(f"  [{r['state']:<12}] {r['event']:<38} {age:>7}{left}")
    if q.get("news"):
        n = q["news"]
        print(f"\n  Sources:")
        for name, s in n["sources"].items():
            extra = ""
            if s["status"] == "ok" and "items_scanned" in s:
                extra = f"{s['items_scanned']} items, {s['leads']} leads"
            elif "queries_answered" in s:
                extra = (f"{s['queries_answered']} answered, "
                         f"{s['queries_refused']} refused")
            else:
                extra = str(s.get("reason", ""))[:60]
            print(f"    [{s['status']:<11}] {name:<22} {extra}")
        if n["coverage_is_incomplete"]:
            print(f"    -> coverage INCOMPLETE: "
                  f"{', '.join(n['sources_unavailable'])} did not answer. "
                  f"Absence of leads is not absence of news.")
        print(f"\n  Leads: {len(n['leads'])} "
              f"({n['recognised_count']} from publishers this registry cites)")
        for l in n["leads"][:10]:
            tag = "*" if l["recognised_publisher"] else " "
            print(f"   {tag} [{l['published']}] {l['event']:<30} "
                  f"{(l['title'] or '')[:52]}")
    print(f"\n  Registry NOT modified. Queue → {q.get('published_to', 'n/a')}")


if __name__ == "__main__":
    main()
