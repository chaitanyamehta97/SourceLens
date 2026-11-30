"""Unit tests for recommender.py: STP T01 hard filters, T02 ranking, T03 no match.

Replaces the old recommender_test.py, which pointed at a test_catalog.json that
no longer exists. Products here are small fictional fx- records built inline, so
every expected result can be checked by hand against SRS v2.0 without reading
recommender.py.
"""

import pytest

from recommender import Recommender

WEIGHTS = {"NOISE_CANCELLING": 3.0, "MICROPHONE": 1.0, "FOLDABLE": 1.0}


def product(
    pid, price, *, type_="OVER_EAR", connection="WIRELESS", tags=(), evidenced=None
):
    """A valid catalog record. `evidenced` lists the attributes that have evidence;
    by default every claimed attribute (type, connection and each tag) has one."""
    if evidenced is None:
        evidenced = ["TYPE", "CONNECTION", *tags]
    return {
        "product_id": pid,
        "price_usd": price,
        "type": type_,
        "connection": connection,
        "feature_tags": list(tags),
        "evidence": [
            {"supported_attribute": attr, "evidence_kind": "SPEC"} for attr in evidenced
        ],
    }


@pytest.fixture
def weights_file(tmp_path):
    import json

    path = tmp_path / "weights.json"
    path.write_text(json.dumps(WEIGHTS), encoding="utf-8")
    return path


def ids(results):
    return [r["product"]["product_id"] for r in results]


# ---------- T01 hard filters (FR-04, FR-09, NFR-04) ----------


def test_budget_is_always_a_hard_filter(weights_file):
    rec = Recommender(
        [product("fx-a", 99.99), product("fx-b", 100.00), product("fx-c", 100.01)],
        weights_file,
    )
    assert sorted(ids(rec.recommend({"budget_usd": "100"}))) == ["fx-a", "fx-b"]


def test_listed_feature_without_evidence_never_passes_a_must_have(weights_file):
    unverified = product(
        "fx-09", 50, tags=["NOISE_CANCELLING"], evidenced=["TYPE", "CONNECTION"]
    )
    verified = product("fx-10", 60, tags=["NOISE_CANCELLING"])
    rec = Recommender([unverified, verified], weights_file)
    prefs = {
        "budget_usd": "500",
        "features": ["NOISE_CANCELLING"],
        "must_haves": ["NOISE_CANCELLING"],
    }
    assert ids(rec.recommend(prefs)) == ["fx-10"]


@pytest.mark.parametrize("wanted", ["WIRED", "WIRELESS"])
def test_connection_both_passes_wired_and_wireless_must_haves(weights_file, wanted):
    rec = Recommender(
        [
            product("fx-both", 80, connection="BOTH"),
            product("fx-wired", 70, connection="WIRED"),
            product("fx-wireless", 60, connection="WIRELESS"),
        ],
        weights_file,
    )
    prefs = {"budget_usd": "500", "connection": wanted, "must_haves": ["CONNECTION"]}
    assert "fx-both" in ids(rec.recommend(prefs))
    assert len(rec.recommend(prefs)) == 2


def test_soft_preferences_never_remove_a_product(weights_file):
    rec = Recommender(
        [product("fx-a", 50), product("fx-b", 60, tags=["MICROPHONE"])], weights_file
    )
    prefs = {"budget_usd": "500", "features": ["MICROPHONE"]}
    assert sorted(ids(rec.recommend(prefs))) == ["fx-a", "fx-b"]


def test_unverified_soft_feature_reads_not_verified_and_scores_nothing(weights_file):
    rec = Recommender(
        [
            product(
                "fx-09", 50, tags=["NOISE_CANCELLING"], evidenced=["TYPE", "CONNECTION"]
            )
        ],
        weights_file,
    )
    [result] = rec.recommend({"budget_usd": "500", "features": ["NOISE_CANCELLING"]})
    assert result["match_summary"] == {"NOISE_CANCELLING": "not met (not verified)"}
    assert result["score"] == 0


# ---------- T02 ranking and limit (FR-05, FR-06) ----------


def test_rank_by_score_then_price_then_id(weights_file):
    catalog = [
        product("fx-mic-cheap", 40, tags=["MICROPHONE"]),  # score 1
        product("fx-anc", 90, tags=["NOISE_CANCELLING"]),  # score 3
        product("fx-tie-b", 30, tags=["FOLDABLE"]),  # score 1, ties fx-tie-a on price
        product("fx-tie-a", 30, tags=["FOLDABLE"]),  # score 1
    ]
    rec = Recommender(catalog, weights_file)
    prefs = {
        "budget_usd": "500",
        "features": ["NOISE_CANCELLING", "MICROPHONE", "FOLDABLE"],
    }
    # 3.0 first; then the 1.0s by lowest price, and the $30 tie by product_id
    assert ids(rec.recommend(prefs)) == ["fx-anc", "fx-tie-a", "fx-tie-b"]


def test_same_request_gives_the_same_order(weights_file):
    catalog = [
        product(f"fx-{i}", 50 + i % 3, tags=["MICROPHONE"] if i % 2 else [])
        for i in range(8)
    ]
    rec = Recommender(catalog, weights_file)
    prefs = {"budget_usd": "500", "features": ["MICROPHONE"]}
    assert ids(rec.recommend(prefs)) == ids(rec.recommend(prefs))


@pytest.mark.parametrize("eligible, shown", [(0, 0), (1, 1), (3, 3), (8, 3)])
def test_at_most_three_results(weights_file, eligible, shown):
    catalog = [product(f"fx-{i}", 10 + i) for i in range(eligible)]
    catalog.append(product("fx-too-expensive", 999))
    rec = Recommender(catalog, weights_file)
    assert len(rec.recommend({"budget_usd": "500"})) == shown


# ---------- T03 no match (FR-10) ----------


def test_no_match_returns_empty_and_never_relaxes(weights_file):
    rec = Recommender([product("fx-a", 50, type_="IN_EAR")], weights_file)
    prefs = {"budget_usd": "500", "type": "OVER_EAR", "must_haves": ["TYPE"]}
    assert rec.recommend(prefs) == []


@pytest.mark.parametrize("budget", [None, "", "abc", "0", "2000.01", "nan", "1.001"])
def test_invalid_budget_raises_before_ranking(weights_file, budget):  # FR-03
    rec = Recommender([product("fx-a", 50)], weights_file)
    with pytest.raises(ValueError):
        rec.recommend({"budget_usd": budget})
