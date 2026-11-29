"""Comprehensive tests for FR-04, FR-05, FR-06, FR-10, and FR-19."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from constants import Connection, FeatureTag, ProductType, SupportedAttribute
from recommender import *

from shared import MET, NOT_MET, NOT_VERIFIED

TEST_CATALOG_PATH = Path(__file__).parent / "test_catalog.json"
WEIGHTS_PATH = Path(__file__).parent / "weights.json"


@pytest.fixture
def base_products() -> list[dict]:
    data = json.loads(TEST_CATALOG_PATH.read_text(encoding="utf-8"))
    return data["products"] if isinstance(data, dict) else data


@pytest.fixture
def recommender(base_products: list[dict]) -> Recommender:
    return Recommender(deepcopy(base_products), WEIGHTS_PATH)


# ---------------------------------------------------------------------------
# Weight loading & criteria helpers
# ---------------------------------------------------------------------------


def test_load_weights_missing_or_none_returns_empty_dict(tmp_path: Path):
    assert load_weights(None) == {}
    assert load_weights(tmp_path / "nonexistent.json") == {}


def test_load_weights_valid_and_casts_to_float(tmp_path: Path):
    weights_file = tmp_path / "custom_weights.json"
    weights_file.write_text(
        json.dumps({"NOISE_CANCELLING": 2, "FOLDABLE": 0.5}),
        encoding="utf-8",
    )
    loaded = load_weights(weights_file)
    assert loaded[SupportedAttribute.NOISE_CANCELLING] == 2.0
    assert isinstance(loaded[SupportedAttribute.NOISE_CANCELLING], float)
    assert loaded[SupportedAttribute.FOLDABLE] == 0.5


def test_load_weights_unknown_key_raises_value_error(tmp_path: Path):
    bad_file = tmp_path / "bad_weights.json"
    bad_file.write_text(json.dumps({"NOT_A_REAL_ATTR": 1.5}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_weights(bad_file)


def test_requested_criteria_and_split_criteria():
    prefs = {
        "type": "OVER_EAR",
        "connection": "WIRELESS",
        "features": ["NOISE_CANCELLING", "MULTIPOINT"],
        "must_haves": ["CONNECTION", "NOISE_CANCELLING"],
    }
    criteria = requested_criteria(prefs)
    assert criteria == {
        SupportedAttribute.TYPE: ProductType.OVER_EAR,
        SupportedAttribute.CONNECTION: Connection.WIRELESS,
        SupportedAttribute.NOISE_CANCELLING: FeatureTag.NOISE_CANCELLING,
        SupportedAttribute.MULTIPOINT: FeatureTag.MULTIPOINT,
    }

    hard, soft = split_criteria(prefs)
    assert hard == {
        SupportedAttribute.CONNECTION: Connection.WIRELESS,
        SupportedAttribute.NOISE_CANCELLING: FeatureTag.NOISE_CANCELLING,
    }
    assert soft == {
        SupportedAttribute.TYPE: ProductType.OVER_EAR,
        SupportedAttribute.MULTIPOINT: FeatureTag.MULTIPOINT,
    }


def test_split_criteria_empty_prefs():
    assert split_criteria({}) == ({}, {})


# ---------------------------------------------------------------------------
# FR-19: match_status & verification states
# ---------------------------------------------------------------------------


def test_match_status_met_not_met_and_not_verified(base_products: list[dict]):
    space_one = next(p for p in base_products if p["product_id"] == "soundcore-space-one")
    evidenced = {e["supported_attribute"] for e in space_one["evidence"]}

    assert (
        match_status(
            space_one,
            SupportedAttribute.NOISE_CANCELLING,
            FeatureTag.NOISE_CANCELLING,
            evidenced,
        )
        == MET
    )
    assert (
        match_status(
            space_one,
            SupportedAttribute.WATER_RESISTANT,
            FeatureTag.WATER_RESISTANT,
            evidenced,
        )
        == NOT_MET
    )

    evidenced_without_anc = evidenced - {SupportedAttribute.NOISE_CANCELLING}
    assert (
        match_status(
            space_one,
            SupportedAttribute.NOISE_CANCELLING,
            FeatureTag.NOISE_CANCELLING,
            evidenced_without_anc,
        )
        == NOT_VERIFIED
    )


def test_recommend_populates_match_summary_including_not_verified(base_products: list[dict]):
    products = deepcopy(base_products)
    space_one = next(p for p in products if p["product_id"] == "soundcore-space-one")
    space_one["evidence"] = [
        e for e in space_one["evidence"] if e["supported_attribute"] != "NOISE_CANCELLING"
    ]

    rec = Recommender(products, WEIGHTS_PATH)
    results = rec.recommend(
        {
            "budget_usd": 150.0,
            "features": ["NOISE_CANCELLING", "WATER_RESISTANT", "FOLDABLE"],
        }
    )
    by_id = {r["product"]["product_id"]: r for r in results}

    space_one_res = by_id["soundcore-space-one"]
    assert space_one_res["match_summary"] == {
        SupportedAttribute.NOISE_CANCELLING: NOT_VERIFIED,
        SupportedAttribute.WATER_RESISTANT: NOT_MET,
        SupportedAttribute.FOLDABLE: MET,
    }
    assert space_one_res["score"] == 1.0
    assert space_one_res["matched_attributes"] == [SupportedAttribute.FOLDABLE]


# ---------------------------------------------------------------------------
# FR-04 & FR-10: Budget, hard must-haves, evidence gating, no relaxation
# ---------------------------------------------------------------------------


def test_budget_hard_filter_exact_boundary_and_over_budget(recommender: Recommender):
    results = recommender.recommend({"budget_usd": 199.99})
    ids = [r["product"]["product_id"] for r in results]
    assert "beats-solo-4" in ids
    assert "beats-powerbeats-pro-2" not in ids


def test_hard_must_haves_filter_and_never_relaxes_fr10(recommender: Recommender):
    prefs = {
        "budget_usd": 500.0,
        "type": "OVER_EAR",
        "connection": "BOTH",
        "features": ["NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE"],
        "must_haves": ["TYPE", "CONNECTION", "NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE"],
    }
    results = recommender.recommend(prefs)
    assert [r["product"]["product_id"] for r in results] == ["soundcore-space-one"]

    impossible_prefs = {
        "budget_usd": 500.0,
        "type": "OVER_EAR",
        "features": ["WATER_RESISTANT"],
        "must_haves": ["TYPE", "WATER_RESISTANT"],
    }
    assert recommender.recommend(impossible_prefs) == []


def test_hard_must_have_without_evidence_is_rejected(base_products: list[dict]):
    products = deepcopy(base_products)
    wf_c510 = next(p for p in products if p["product_id"] == "sony-wf-c510")
    wf_c510["evidence"] = [
        e for e in wf_c510["evidence"] if e["supported_attribute"] != "MULTIPOINT"
    ]

    rec = Recommender(products, WEIGHTS_PATH)
    results = rec.recommend(
        {
            "budget_usd": 500.0,
            "features": ["MULTIPOINT"],
            "must_haves": ["MULTIPOINT"],
        }
    )
    ids = [r["product"]["product_id"] for r in results]
    assert "sony-wf-c510" not in ids
    assert "soundcore-space-one" in ids


# ---------------------------------------------------------------------------
# FR-05 & FR-06: Scoring, default/custom weights, tie-breaking, and TOP_N
# ---------------------------------------------------------------------------


def test_scoring_with_must_haves_and_soft_features(recommender: Recommender):
    prefs = {
        "budget_usd": 300.0,
        "connection": "BOTH",
        "features": ["NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE", "WATER_RESISTANT", "MICROPHONE"],
        "must_haves": ["CONNECTION", "MULTIPOINT"],
    }
    results = recommender.recommend(prefs)

    assert [r["product"]["product_id"] for r in results] == ["soundcore-space-one"]
    assert results[0]["score"] == 3.0
    assert results[0]["matched_attributes"] == [
        SupportedAttribute.CONNECTION,
        SupportedAttribute.MULTIPOINT,
        SupportedAttribute.NOISE_CANCELLING,
        SupportedAttribute.FOLDABLE,
        SupportedAttribute.MICROPHONE,
    ]


def test_default_weight_used_when_attribute_not_in_weights_file(
    base_products: list[dict], tmp_path: Path
):
    partial_weights = tmp_path / "partial_weights.json"
    # Only FOLDABLE is weighted; MICROPHONE falls back to DEFAULT_WEIGHT (1.0).
    partial_weights.write_text(json.dumps({"FOLDABLE": 5.0}), encoding="utf-8")

    rec = Recommender(deepcopy(base_products), partial_weights)
    results = rec.recommend(
        {
            "budget_usd": 500.0,
            "features": ["FOLDABLE", "MICROPHONE"],
        }
    )
    by_id = {r["product"]["product_id"]: r["score"] for r in results}
    assert DEFAULT_WEIGHT == 1.0
    assert by_id["soundcore-space-one"] == 6.0
    assert by_id["beats-solo-4"] == 6.0
    assert by_id["sony-wf-c510"] == 1.0
    assert "beats-powerbeats-pro-2" not in by_id  # truncated by TOP_N = 3

def test_ranking_order_score_then_price_then_product_id(base_products: list[dict]):
    products = deepcopy(base_products)
    space_one = next(p for p in products if p["product_id"] == "soundcore-space-one")
    wf_c510 = next(p for p in products if p["product_id"] == "sony-wf-c510")

    # Tie price_usd so the second sort key does not separate the two products.
    space_one["price_usd"] = 100.0
    wf_c510["price_usd"] = 100.0

    # Match all 4 requested features on wf_c510 so both products tie on score (4.0).
    wf_c510["feature_tags"] = ["NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE", "MICROPHONE"]
    wf_c510["evidence"].extend(
        [
            {
                "evidence_id": "sony-wf-c510-e-test-anc",
                "supported_attribute": "NOISE_CANCELLING",
                "factual_claim": "Test evidence for noise cancelling.",
                "evidence_kind": "SPEC",
                "source_name": "Test source",
                "source_url": "https://example.com/wf-c510",
                "checked_on": "2026-11-28",
            },
            {
                "evidence_id": "sony-wf-c510-e-test-fold",
                "supported_attribute": "FOLDABLE",
                "factual_claim": "Test evidence for foldable design.",
                "evidence_kind": "SPEC",
                "source_name": "Test source",
                "source_url": "https://example.com/wf-c510",
                "checked_on": "2026-11-28",
            },
        ]
    )

    rec = Recommender(products, WEIGHTS_PATH)
    results = rec.recommend(
        {
            "budget_usd": 500.0,
            "features": ["NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE", "MICROPHONE"],
        }
    )

    # With score and price tied, "sony-wf-c510" sorts ahead of "soundcore-space-one" by product_id.
    assert results[0]["product"]["product_id"] == "sony-wf-c510"
    assert results[1]["product"]["product_id"] == "soundcore-space-one"
    assert results[0]["score"] == results[1]["score"] == 4.0
    assert ranking_key(results[0]) < ranking_key(results[1])

def test_top_n_caps_results_at_three(recommender: Recommender):
    assert TOP_N == 3
    results = recommender.recommend({"budget_usd": 500.0, "features": ["MICROPHONE"]})
    assert len(results) == TOP_N