"""Ranking explanation in evidence.py (FR-05, FR-06; T06 pilot finding).

All three pilot testers said they could not tell why #1 ranked first.
These tests pin the sentence to the real ranking rule: score, then price,
then product_id (recommender.ranking_key).
"""

from datetime import date

from evidence import MAX_SENTENCES, explain_results, ranking_sentence
from shared import MET, NOT_MET

TODAY = date(2026, 12, 4)


def result(pid, price, summary, must_haves=(), score=None):
    """A Recommender-shaped result; score defaults to the number of MET items."""
    met = [a for a, s in summary.items() if s == MET]
    evidence = [
        {
            "evidence_id": f"{pid}-{a}",
            "supported_attribute": a,
            "factual_claim": f"{a} claim.",
            "evidence_kind": "SPEC",
            "source_name": "Maker page",
            "source_url": f"https://{pid}.example.com/specs",
            "checked_on": "2026-11-07",
        }
        for a in [*must_haves, *met]
    ]
    return {
        "product": {"product_id": pid, "price_usd": price, "evidence": evidence},
        "score": float(len(met)) if score is None else score,
        "matched_attributes": [*must_haves, *met],
        "match_summary": dict(summary),
    }


BOTH = {"NOISE_CANCELLING": MET, "MULTIPOINT": MET}
ONE = {"NOISE_CANCELLING": MET, "MULTIPOINT": NOT_MET}


def test_higher_score_is_explained():
    results = [result("a", 99, BOTH), result("b", 49, ONE)]
    assert ranking_sentence(results, 0) == (
        "Ranked #1: matches 2 of 2 preferences you asked for; "
        "ranked above #2, which matches fewer preferences."
    )
    assert ranking_sentence(results, 1) == (
        "Ranked #2: matches 1 of 2 preferences you asked for; "
        "#1 matches more of your preferences."
    )


def test_tie_broken_by_price_is_explained():
    results = [result("b", 99.99, BOTH), result("a", 249.0, BOTH)]
    assert ranking_sentence(results, 0).endswith(
        "ranked above #2 because it costs less."
    )
    assert ranking_sentence(results, 1).endswith("#1 costs less.")


def test_full_tie_says_it_is_listed_by_name():  # what confused the testers
    results = [result("airpods", 249.0, BOTH), result("powerbeats", 249.0, BOTH)]
    assert ranking_sentence(results, 0).endswith(
        "tied with #2 on preferences and price, so listed by name."
    )


def test_must_haves_are_counted_separately():
    results = [result("a", 99, ONE, must_haves=("CONNECTION",))]
    assert ranking_sentence(results, 0) == (
        "Ranked #1: meets your 1 must-have and "
        "matches 1 of 2 other preferences you asked for."
    )


def test_budget_only_search():
    results = [result("a", 59, {}), result("b", 69, {})]
    assert ranking_sentence(results, 0) == (
        "Ranked #1: within your budget, with no other preferences set; "
        "ranked above #2 because it costs less."
    )


def test_counts_come_from_match_summary_not_the_score():
    """If weights.json changes, the score stops equalling the count."""
    results = [result("a", 99, BOTH, score=3.5)]
    assert "matches 2 of 2" in ranking_sentence(results, 0)


def test_explanation_never_exceeds_three_sentences():  # FR-06
    many = {a: MET for a in ("NOISE_CANCELLING", "MULTIPOINT", "MICROPHONE")}
    explained = explain_results([result("a", 99, many, must_haves=("TYPE",))], TODAY)
    item = explained[0]
    assert 1 + len(item["reasons"]) <= MAX_SENTENCES


def test_sources_cover_every_matched_attribute():  # FR-08: nothing loses its source
    many = {a: MET for a in ("NOISE_CANCELLING", "MULTIPOINT", "MICROPHONE")}
    explained = explain_results([result("a", 99, many, must_haves=("TYPE",))], TODAY)
    shown = {row["attribute"] for row in explained[0]["evidence_rows"]}
    assert shown == {"TYPE", "NOISE_CANCELLING", "MULTIPOINT", "MICROPHONE"}
