"""News narrative sentiment: measured, and measured honestly.

Roadmap item `sentiment-nlp`. Three things about this are deliberate.

NOT A NEURAL MODEL. Doc 001 invariant 3 requires explainable models and the
anti-pattern list forbids black-box scoring. A classifier cannot show which
words moved a score; this publishes them per item.

THE AXIS IS SUPPLY, NOT TONE. A general sentiment model would score "tanker
attacks" as negative when it is bullish for crude, and "ceasefire" as positive
when it is bearish. It would be confidently backwards.

IT DOES NOT FEED THE COMPOSITE. It has no validation history — it starts
today. Three plausible signals dissolved under proper testing earlier in this
session; an untested fourth does not get a vote.

ON THE 90% FIGURE. The lexicon was ADJUSTED AFTER SEEING the evaluation set,
so 18/20 is in-sample and optimistic. It is reported because a measured and
disclosed weakness beats an unmeasured claim, not because it estimates
out-of-sample accuracy — which is unknown. The tests below therefore assert a
floor well under the in-sample figure, and assert the disclosure itself.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import src.intelligence.market_sentiment.news_narrative as nn

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "tests" / "fixtures" / "sentiment_labels.json"


def _labels():
    return json.loads(LABELS.read_text())["items"]


def _pred(title: str) -> str:
    r = nn.score_text(title)
    if r["unreliable"]:
        return "declined"
    s = r["score"]
    return "bullish" if s > 0.1 else "bearish" if s < -0.1 else "neutral"


# ------------------------------------------------------- the measurement

def test_no_headline_is_scored_with_the_wrong_sign():
    """The one failure mode that matters. A missed call costs nothing; a
    confidently inverted call is worse than no signal."""
    # Known, documented failures are tracked by
    # test_known_failures_are_recorded_and_still_failing. This test guards
    # against NEW inversions, so folding the known one in here would make it
    # permanently red and useless as a regression guard.
    wrong = []
    for it in [i for i in _labels() if not i.get("known_failure")]:
        p = _pred(it["title"])
        if p in ("bullish", "bearish") and it["expected"] in ("bullish", "bearish") \
                and p != it["expected"]:
            wrong.append((it["title"], it["expected"], p))
    assert not wrong, f"inverted: {wrong}"


def test_accuracy_has_not_collapsed():
    """A floor, not the in-sample figure. 18/20 was measured AFTER tuning on
    this very set, so asserting 90% would pin an optimistic number."""
    labels = [i for i in _labels() if not i.get("known_failure")]
    ok = sum(1 for it in labels if _pred(it["title"]) == it["expected"])
    assert ok / len(labels) >= 0.70, f"{ok}/{len(labels)} — re-check the lexicon"


def test_known_failures_are_recorded_and_still_failing():
    """If a known failure starts passing, this fails so the record gets
    updated rather than quietly becoming stale praise."""
    meta = json.loads(LABELS.read_text())
    known = [i for i in meta["items"] if i.get("known_failure")]
    assert known, "the known-failure record was emptied"
    assert "parser badly" in meta["_known_failures"]
    for it in known:
        if _pred(it["title"]) == it["expected"]:
            pytest.fail(
                f"known failure now passes: {it['title']!r}. Good — remove "
                f"the known_failure flag and update _known_failures.")


def test_the_in_sample_limitation_is_disclosed():
    """If the caveat is ever dropped, this fails. The number is only honest
    while it is labelled."""
    meta = json.loads(LABELS.read_text())
    assert "optimistic in-sample" in meta["_limitation"]
    assert "SMALL" in meta["_limitation"]


# ------------------------------------------------ the bugs it actually had

def test_a_compound_word_does_not_match_its_parts():
    """'Hormuz reopens, tanker traffic resumes to pre-war levels' scored +0.50
    BULLISH because stripping the hyphen turned 'pre-war' into ' war '. On a
    headline about the strait REOPENING."""
    r = nn.score_text("Hormuz reopens, tanker traffic resumes to pre-war levels")
    assert r["score"] < -0.1, f"scored {r['score']}; compound matching regressed"
    assert "war" not in [h["term"] for h in r["terms_fired"]]


def test_a_phrase_beats_the_sum_of_its_words():
    """'Sanctions lifted' scored ~0.0 because sanctions (+0.7) and lifted
    (-0.7) cancelled. The phrase is unambiguously bearish."""
    r = nn.score_text("Sanctions lifted on Iranian crude exports")
    assert r["score"] < -0.5
    assert any(h.get("phrase") for h in r["terms_fired"])


def test_a_reversing_construction_declines_rather_than_guesses():
    """'Oil Gives Back War Premium After Tanker Attacks Spark Rally' says
    prices FELL while its vocabulary says the opposite. Scored +0.38 bullish
    in the first version."""
    r = nn.score_text("Oil Gives Back War Premium After Tanker Attacks Spark Rally")
    assert r["unreliable"] is True
    assert r["score"] == 0.0
    assert r["reversal_phrase"] == "gives back"


def test_a_negated_term_is_dropped_not_flipped():
    """Inventing a magnitude for 'no ceasefire' would be guessing."""
    r = nn.score_text("No ceasefire agreed as talks collapse")
    assert any(h["negated"] for h in r["terms_fired"])
    assert all(h["weight"] == 0.0 for h in r["terms_fired"] if h["negated"])


# --------------------------------------------------- explainability

def test_every_score_publishes_the_terms_that_made_it():
    """Invariant 2: every analytical output must have supporting evidence."""
    d = nn.build()
    for it in d["items"]:
        assert "terms_fired" in it
        if abs(it["sentiment"]) > 0.1:
            assert it["terms_fired"], f"scored {it['sentiment']} with no terms"


def test_the_score_is_reproducible_from_the_published_terms():
    r = nn.score_text("Drone attack halts output at major Russian refinery")
    fired = [h for h in r["terms_fired"] if not h["negated"]]
    assert r["score"] == pytest.approx(
        sum(h["weight"] for h in fired) / len(fired), abs=0.001)


# ------------------------------------------------- it does not get a vote

def test_it_is_not_wired_into_the_composite():
    d = nn.build()
    assert d["feeds_the_composite"] is False
    assert "RESEARCH ONLY" in d["decision_use"]
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert "news_narrative" not in comp, (
        "the composite imports the news sentiment; it has no validation "
        "history and must not influence sizing")


def test_the_scoring_axis_is_documented_in_the_artifact():
    d = nn.build()
    assert "NOT positive versus negative" in d["scoring_axis"]


# ------------------------------------------------------- source honesty

def test_a_dead_source_is_reported_not_silently_dropped(monkeypatch):
    monkeypatch.setattr(nn, "_get", lambda url: (None, "HTTPError: 403"))
    d = nn.build()
    assert d["coverage_is_incomplete"] is True
    assert len(d["sources_unavailable"]) == len(nn.FEEDS)
    assert d["news_sentiment"] is None


def test_a_thin_sample_warns():
    d = nn.build()
    ws = nn._warnings(d)
    assert any("RESEARCH ONLY" in w for w in ws)
    if d["items_with_sentiment_terms"] < 5:
        assert any("too thin" in w for w in ws)
