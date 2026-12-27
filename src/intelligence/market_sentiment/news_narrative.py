"""News narrative sentiment for oil, scored by an auditable lexicon.

Roadmap item `sentiment-nlp`, listed as "AI-assisted news/narrative clustering".
What got built is deliberately NOT a neural model, and the reasons are
architectural rather than practical.

WHY NOT A TRANSFORMER. Doc 001 invariant 3 requires models to remain
explainable, and docs/CLAUDE.md lists "black-box decisions or hidden scoring"
as an anti-pattern. A fine-tuned sentiment classifier cannot show which words
moved a score. This can: every item publishes the exact terms that fired.

WHY AN OFF-THE-SHELF SENTIMENT MODEL WOULD GET THE SIGN WRONG. General-purpose
sentiment is trained on whether text is POSITIVE OR NEGATIVE IN TONE. For oil
PRICE the relevant axis is supply loss versus supply glut, and the two are
frequently opposed. A real headline from this week:

    "Oil Gives Back War Premium After Tanker Attacks Spark Rally"

Any general model scores "tanker attacks" as strongly negative. For crude
price it is bullish — attacks remove barrels. Conversely "peace deal",
"ceasefire" and "production restart" read as positive in tone and are bearish
for price. A borrowed model would be confidently backwards, which is worse
than having no model.

THIS DOES NOT FEED THE COMPOSITE, AND THAT IS NOT TIMIDITY. There is no
history to test it against: it starts today. Three times in this session a
plausible-looking signal dissolved under a proper alignment or rank test — the
inventory lookahead, the geopolitical regressor, the |surprise_z| magnitude
finding. Wiring an untested fourth into position sizing would repeat exactly
the mistake the rest of the session was spent removing. It publishes as
research, is recorded by artifact-history, and becomes testable in about two
years. The artifact says so in a field, not a comment.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = _REPO_ROOT / "data"
HTTP_TIMEOUT_S = 20

# Measured from this container on 2026-12-27. S&P (403), Reuters (301) and
# offshore-energy (429) refused; Rigzone and FT returned one item each.
FEEDS = {
    "oilprice.com": "https://oilprice.com/rss/main",
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "BBC Business": "https://feeds.bbci.co.uk/news/business/rss.xml",
}

# An item must mention one of these to be scored at all. Without it a feed of
# general business news drowns the oil signal.
RELEVANCE = (
    "oil", "crude", "opec", "petroleum", "refinery", "refining", "tanker",
    "pipeline", "barrel", "brent", "wti", "diesel", "gasoline", "lng",
    "natural gas", "hormuz", "strait", "sanction", "embargo", "spr",
)

# THE AXIS IS SUPPLY LOSS vs SUPPLY GLUT, NOT GOOD NEWS vs BAD NEWS.
# Positive weight = upward pressure on crude price.
LEXICON: dict[str, float] = {
    # supply removed — bullish for price
    "attack": 1.0, "attacks": 1.0, "struck": 0.8, "strike": 0.6,
    "sabotage": 1.0, "mine": 0.6, "drone": 0.7, "missile": 0.8,
    "blockade": 1.0, "closure": 1.0, "closed": 0.7, "shut": 0.7,
    "halt": 0.8, "halted": 0.8, "suspend": 0.7, "suspended": 0.7,
    "outage": 0.9, "disruption": 0.9, "disrupted": 0.9, "shortage": 1.0,
    "sanction": 0.7, "sanctions": 0.7, "embargo": 0.9,
    "cut": 0.6, "cuts": 0.6, "curb": 0.5, "deficit": 0.8, "draw": 0.6,
    "escalation": 0.8, "escalate": 0.8, "war": 0.5, "conflict": 0.5,
    "seized": 0.8, "seizure": 0.8, "fire": 0.5, "explosion": 0.8,
    "force majeure": 1.0, "premium": 0.4, "rally": 0.6, "surge": 0.6,
    # supply returning or demand falling — bearish for price
    "glut": -1.0, "oversupply": -1.0, "surplus": -0.9, "build": -0.6,
    "builds": -0.6, "ceasefire": -0.9, "truce": -0.9, "peace": -0.7,
    "deal": -0.4, "agreement": -0.4, "resume": -0.8, "resumed": -0.8,
    "restart": -0.8, "reopen": -0.9, "reopened": -0.9, "restored": -0.8,
    "boost": -0.6, "increase": -0.5, "raise": -0.5, "ramp": -0.6,
    "record output": -0.9, "waiver": -0.6, "lifted": -0.7, "eased": -0.6,
    "slump": -0.7, "plunge": -0.7, "fell": -0.5, "falls": -0.5,
    "demand destruction": -0.8, "recession": -0.7, "slowdown": -0.6,
    # Inflections the measurement caught missing: "reopens" and "resumes"
    # were absent while "reopen"/"reopened" were present, so a reopening
    # headline scored on its other words instead.
    "reopens": -0.9, "resumes": -0.8, "restarts": -0.8, "lifts": -0.7,
    "widen": -0.6, "widens": -0.6, "creep up": -0.5, "rig count": -0.3,
    "unlocking": -0.5, "megafield": -0.6, "pushed back": 0.6,
}

# Phrases whose meaning is not the sum of their words. Checked BEFORE the
# single-term pass and, when matched, they replace it: "sanctions lifted"
# scored ~0.0 because "sanctions" (+0.7) and "lifted" (-0.7) cancelled, when
# the phrase is unambiguously bearish.
PHRASES: dict[str, float] = {
    "sanctions lifted": -0.9,
    "sanctions eased": -0.8,
    "sanctions imposed": 0.8,
    "sanctions tightened": 0.8,
    "glut pushed back": 0.7,
    "surplus pushed back": 0.7,
    "output cut": 0.7,
    "output boost": -0.7,
    "production halt": 0.9,
    "supply glut": -1.0,
}

# Stored WITHOUT a trailing space. The first version stored "no " and
# compared it against a lookback window that ended just before the term's
# leading space, so the window read "...no" and endswith("no ") could never
# match. Negation detection silently never fired on anything — found by the
# test that asserts it does.
NEGATORS = ("no", "not", "never", "without", "denies", "denied",
            "rules out", "unlikely", "fails to", "failed to")

# Constructions that REVERSE the sentence against its own vocabulary. This is
# the demonstrated weakness of any bag-of-words scorer, and it showed up
# immediately on the very headline that motivated the design:
#
#   "Oil Gives Back War Premium After Tanker Attacks Spark Rally"
#
# which scored +0.38 bullish from "attacks, war, premium, rally" while saying
# prices FELL. When one of these appears the item's score is zeroed and
# flagged, rather than guessed at — a known-unreliable reading is reported as
# unreliable, not as a number.
REVERSALS = ("gives back", "give back", "gave back", "pares", "pared",
             "erases", "erased", "unwinds", "unwound", "despite",
             "even as", "shrugs off", "shrugged off", "fades", "faded",
             "retreats", "retreated", "reverses", "reversed")


# ------------------------------------------------------------------ fetch

def _get(url: str) -> tuple[bytes | None, str | None]:
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "oil-intelligence-platform/1.0"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r:
            return r.read(), None
    except Exception as exc:                               # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def _items(raw: str) -> list[dict[str, str]]:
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


def _pubdate(s: str) -> str | None:
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:                                      # noqa: BLE001
        return None


# ------------------------------------------------------------------ score

def score_text(text: str) -> dict[str, Any]:
    """Score one item. Returns the terms that fired, so it can be audited."""
    # Hyphens are NOT treated as word breaks. Stripping them turned "pre-war
    # levels" into " war ", scoring "Hormuz reopens, tanker traffic resumes to
    # pre-war levels" at +0.50 BULLISH — the exact opposite of its meaning,
    # and on a headline about the strait reopening. Compounds stay joined so
    # "pre-war" cannot match "war".
    low = " " + re.sub(r"[^a-z0-9 -]+", " ", text.lower()) + " "
    low = re.sub(r"\s+", " ", low)
    reversal = next((r for r in REVERSALS if r in low), None)
    if reversal:
        return {"score": 0.0, "terms_fired": [], "terms_counted": 0,
                "unreliable": True, "reversal_phrase": reversal}
    hits: list[dict[str, Any]] = []
    total = 0.0
    for phrase, weight in PHRASES.items():
        pidx = low.find(phrase)
        if pidx < 0:
            continue
        # Phrases must honour negation too. The first version returned before
        # the negation check, so "OPEC fails to agree output cut" scored +0.70
        # — reading a FAILURE to cut as a cut.
        pwin = low[max(0, pidx - 16):pidx].rstrip()
        if any(pwin.endswith(n) for n in NEGATORS):
            return {"score": 0.0, "terms_counted": 0, "unreliable": False,
                    "reversal_phrase": None,
                    "terms_fired": [{"term": phrase, "weight": 0.0,
                                     "negated": True, "phrase": True}]}
        return {"score": weight, "terms_counted": 1, "unreliable": False,
                "reversal_phrase": None,
                "terms_fired": [{"term": phrase, "weight": weight,
                                 "negated": False, "phrase": True}]}
    for term, weight in LEXICON.items():
        idx = low.find(f" {term} ") if " " not in term else low.find(term)
        if idx < 0:
            continue
        # A negated term is dropped rather than flipped: "no ceasefire" is not
        # reliably the same strength as "ceasefire" with the sign reversed,
        # and inventing a magnitude for it would be guessing.
        window = low[max(0, idx - 16):idx].rstrip()
        negated = any(window.endswith(n) for n in NEGATORS)
        if negated:
            hits.append({"term": term, "weight": 0.0, "negated": True})
            continue
        hits.append({"term": term, "weight": weight, "negated": False})
        total += weight
    n = sum(1 for h in hits if not h["negated"])
    # Mean rather than sum: a long headline must not outscore a sharp one
    # merely by containing more words.
    return {"score": round(total / n, 3) if n else 0.0,
            "terms_fired": hits, "terms_counted": n, "unreliable": False,
            "reversal_phrase": None}


def _relevant(text: str) -> list[str]:
    low = text.lower()
    return [t for t in RELEVANCE if t in low]


# ---------------------------------------------------------------- cluster

def _cluster(items: list[dict[str, Any]], min_shared: int = 2
             ) -> list[dict[str, Any]]:
    """Group items by shared salient terms. No ML: with a corpus this size
    (tens of items a day) any unsupervised model would be fitting noise, and
    could not explain its groupings."""
    groups: dict[str, list[int]] = {}
    for i, it in enumerate(items):
        for term in it["relevance_terms"]:
            groups.setdefault(term, []).append(i)
    out = []
    for term, idxs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(idxs) < min_shared:
            continue
        scores = [items[i]["sentiment"] for i in idxs]
        out.append({
            "narrative": term,
            "item_count": len(idxs),
            "mean_sentiment": round(sum(scores) / len(scores), 3),
            "direction": ("bullish" if sum(scores) / len(scores) > 0.1
                          else "bearish" if sum(scores) / len(scores) < -0.1
                          else "mixed"),
            "headlines": [items[i]["title"][:110] for i in idxs[:4]],
        })
    return out


# ------------------------------------------------------------------ build

def build(today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    sources: dict[str, Any] = {}
    scored: list[dict[str, Any]] = []

    for name, url in FEEDS.items():
        raw, err = _get(url)
        if raw is None:
            sources[name] = {"status": "unavailable", "reason": err}
            continue
        items = _items(raw.decode("utf-8", "replace"))
        kept = 0
        for it in items:
            # Relevance may use the description, but SCORING uses the title
            # only. Scoring the description pulled terms from unrelated
            # sentences: "Russia's Oil Revenue Heads for Six-Year Low" scored
            # +0.60 on a "surge" that appeared further down the body, and an
            # oversupply story picked up "attacks, disruption, war" the same
            # way. A headline is one claim; a description is several.
            blob = f"{it['title']} {it['description']}"
            rel = _relevant(blob)
            if not rel:
                continue
            s = score_text(it["title"])
            scored.append({
                "source": name,
                "title": it["title"],
                "url": it["link"],
                "published": _pubdate(it["pubdate"]),
                "relevance_terms": rel,
                "sentiment": s["score"],
                "terms_fired": [h["term"] for h in s["terms_fired"]
                                if not h["negated"]],
                "terms_negated": [h["term"] for h in s["terms_fired"]
                                  if h["negated"]],
                "unreliable": s["unreliable"],
                "reversal_phrase": s["reversal_phrase"],
            })
            kept += 1
        sources[name] = {"status": "ok", "items": len(items),
                         "oil_relevant": kept}

    unavailable = [k for k, v in sources.items() if v["status"] != "ok"]
    with_terms = [s for s in scored if s["terms_fired"]]
    mean = (round(sum(s["sentiment"] for s in with_terms) / len(with_terms), 3)
            if with_terms else None)

    return {
        "as_of": today.isoformat(),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "news_sentiment": mean,
        "label": ("supply-loss leaning" if mean and mean > 0.1
                  else "supply-return leaning" if mean and mean < -0.1
                  else "mixed" if mean is not None else None),
        "items_scored": len(scored),
        "items_with_sentiment_terms": len(with_terms),
        "sources": sources,
        "sources_unavailable": unavailable,
        "coverage_is_incomplete": bool(unavailable),
        "narratives": _cluster(scored),
        "items": sorted(scored, key=lambda s: -abs(s["sentiment"]))[:25],
        # The two fields that keep this honest.
        "feeds_the_composite": False,
        "decision_use": (
            "RESEARCH ONLY. This signal has no validation history — it starts "
            "today. It is deliberately not wired into the composite, the "
            "confidence score or position sizing. Three plausible signals "
            "dissolved under proper testing earlier in this session; an "
            "untested fourth will not be given a vote. artifact-history is "
            "recording it so it becomes testable in roughly two years."
        ),
        "scoring_axis": (
            "Supply loss versus supply glut, NOT positive versus negative "
            "tone. 'Tanker attacks' is bullish for crude; 'ceasefire' is "
            "bearish. A general-purpose sentiment model would invert both."
        ),
        "method": (
            "Explicit lexicon of {len} weighted terms, mean over the terms "
            "that fired, negations dropped rather than sign-flipped. Every "
            "item publishes the terms that fired so any score can be audited. "
            "No ML: at tens of items a day an unsupervised model would fit "
            "noise and could not explain its groupings."
        ).replace("{len}", str(len(LEXICON))),
    }


def publish(today: date | None = None) -> dict[str, Any]:
    out = build(today)
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "news_narrative.json").write_text(
            json.dumps({"status": "success", "data": out,
                        "warnings": _warnings(out)}, indent=2) + "\n")
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def _warnings(d: dict[str, Any]) -> list[str]:
    w = ["RESEARCH ONLY — no validation history; not wired into the composite, "
         "confidence or sizing."]
    if d["coverage_is_incomplete"]:
        w.append(f"{len(d['sources_unavailable'])} source(s) did not answer: "
                 f"{', '.join(d['sources_unavailable'])}. Absence of news is "
                 f"not the same as no news.")
    if d["items_with_sentiment_terms"] < 5:
        w.append(f"Only {d['items_with_sentiment_terms']} item(s) carried any "
                 f"scoring term; the mean is too thin to read.")
    return w


def main() -> None:
    d = publish()
    print("News narrative sentiment (RESEARCH ONLY)")
    print("=" * 62)
    print(f"  {d['news_sentiment']}  ({d['label']})  "
          f"from {d['items_with_sentiment_terms']} scoring items "
          f"of {d['items_scored']} oil-relevant\n")
    for name, s in d["sources"].items():
        if s["status"] == "ok":
            print(f"    [ok         ] {name:<16} {s['items']:>3} items, "
                  f"{s['oil_relevant']:>2} oil-relevant")
        else:
            print(f"    [unavailable] {name:<16} {str(s['reason'])[:44]}")
    if d["narratives"]:
        print("\n  Narratives:")
        for n in d["narratives"][:6]:
            print(f"    {n['narrative']:<14} {n['item_count']:>2} items  "
                  f"{n['mean_sentiment']:+.2f} {n['direction']}")
    print("\n  Strongest items:")
    for it in d["items"][:6]:
        print(f"    {it['sentiment']:+.2f} [{it['source'][:12]:<12}] "
              f"{it['title'][:52]}")
        print(f"           terms: {', '.join(it['terms_fired']) or 'none'}")
    print(f"\n  Feeds the composite: {d['feeds_the_composite']}")


if __name__ == "__main__":
    main()
