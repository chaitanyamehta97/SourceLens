"""End-to-end tests for SourceLens starting from the Streamlit frontend (app.py).

Drives the real app.py UI via Streamlit's headless AppTest against the real
catalog.json and weights.json, and verifies the evidence.py domain contract.

Run from the repo root:
    python -m pytest -v tests/test_e2e.py
"""

from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import catalog_loader
from app import plain
from evidence import MAX_REASONS, explain_recommendation, format_reason
from preferences import build_request
from price_note import PRICE_NOTE
from recommender import Recommender
from shared import MET, NOT_VERIFIED

ROOT = Path(__file__).parents[1]
APP = str(ROOT / "app.py")
CATALOG = ROOT / "catalog.json"
WEIGHTS = ROOT / "weights.json"
NOTICE = "not from a generative AI model"


@pytest.fixture(autouse=True)
def fresh_cache():
    """Ensure every test starts with a clean Streamlit resource cache."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def open_app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=30).run()


# ---------- Frontend-to-Backend E2E Journeys ----------


def test_e2e_fe_full_user_journey_recommend_sources_and_reset():
    """Full UI flow: load -> set prefs & must-have -> submit -> verify cards/sources -> reset."""
    at = open_app()
    assert not at.exception
    assert any(NOTICE in info.value for info in at.info)  # FR-17
    assert not at.button[0].disabled

    # 1) Interact with real FE controls (FR-02)
    at.selectbox[1].select("WIRELESS").run()
    at.multiselect[0].select("NOISE_CANCELLING").run()
    at.multiselect[0].select("MULTIPOINT").run()
    at.text_input[0].input("300")
    at.toggle[0].set_value(True)  # Must-have: Wireless

    # 2) Submit from FE
    at.button[0].click().run()
    assert not at.exception
    assert not at.error
    assert [s.value for s in at.subheader] == ["Your preferences", "Recommendations"]

    # 3) Verify FE recommendations match the real recommender (FR-04..FR-06)
    request = at.session_state["request"]
    expected = Recommender(catalog_loader.load_catalog(CATALOG), WEIGHTS).recommend(
        request.to_recommender_prefs()
    )
    assert 0 < len(expected) <= 3

    cards = [m.value for m in at.markdown if m.value.startswith("**#")]
    assert len(cards) == len(expected)
    for card, result in zip(cards, expected, strict=True):
        assert plain(result["product"]["name"]) in card

    # 4) Verify FR-18 price captions appear on every card
    price_captions = [c.value for c in at.caption if PRICE_NOTE in c.value]
    assert len(price_captions) == len(expected)

    # 5) Verify FR-07 / FR-08 / SEC-02 Sources expander for every result
    assert len(at.expander) == len(expected)
    for panel, result in zip(at.expander, expected, strict=True):
        assert panel.label.startswith("Sources for these reasons")
        panel_md = " ".join(m.value for m in panel.markdown)
        for ev in result["product"]["evidence"]:
            if ev["supported_attribute"] in result["matched_attributes"]:
                assert plain(ev["factual_claim"]) in panel_md
        panel_caps = " ".join(c.value for c in panel.caption)
        assert "checked" in panel_caps and "](https://" in panel_caps

    # 6) Click Reset and verify FE returns to clean default state (FR-12)
    reset_btn = next(b for b in at.button if b.label == "Reset")
    reset_btn.click().run()
    assert at.text_input[0].value == ""
    assert at.selectbox[0].value is None and at.selectbox[1].value is None
    assert at.multiselect[0].value == []
    assert len(at.toggle) == 0
    assert "Recommendations" not in [s.value for s in at.subheader]
    assert not at.error


def test_e2e_fe_invalid_budget_blocks_then_recovers():
    """FR-03: invalid budget shows an inline error and blocks ranking; valid budget recovers."""
    at = open_app()
    at.text_input[0].input("abc")
    at.button[0].click().run()
    assert at.error
    assert "Recommendations" not in [s.value for s in at.subheader]

    at.text_input[0].input("200")
    at.button[0].click().run()
    assert not at.exception
    assert not at.error
    assert "Recommendations" in [s.value for s in at.subheader]


def test_e2e_fe_no_matches_lists_hard_filters_without_relaxing():
    """FR-10: impossible budget + must-have shows 'No matches found.' and lists active filters."""
    at = open_app()
    at.multiselect[0].select("NOISE_CANCELLING").run()
    at.text_input[0].input("5")
    at.toggle[0].set_value(True)
    at.button[0].click().run()

    assert not at.exception
    assert any("No matches found" in w.value for w in at.warning)
    body = " ".join(m.value for m in at.markdown)
    assert "budget up to $5" in body
    assert "must have Active noise cancelling" in body


# ---------- Evidence Module Contract on Real Catalog ----------


def test_e2e_evidence_module_grounding_cap_staleness_and_spec_priority():
    """Verifies evidence.py (FR-06, FR-07, FR-09, FR-15, §4.2, ADR-0001) on catalog.json."""
    products = catalog_loader.load_catalog(CATALOG)
    req, errors = build_request(
        budget_raw="500",
        connection_value="WIRELESS",
        features=["NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE"],
        must_have={"WIRELESS": True},
    )
    assert errors == {} and req is not None

    results = Recommender(products, WEIGHTS).recommend(req.to_recommender_prefs())
    assert results

    top = results[0]
    today = date(2026, 11, 29)
    explained = explain_recommendation(top, today)

    # FR-06: capped at 3 reasons; budget never appears
    assert len(explained["reasons"]) <= MAX_REASONS
    assert len(explained["evidence_rows"]) == len(explained["reasons"])
    valid_ids = {ev["evidence_id"] for ev in top["product"]["evidence"]}
    for reason in explained["reasons"]:
        assert reason["product_id"] == top["product"]["product_id"]
        assert reason["evidence_id"] in valid_ids
        assert "budget" not in reason["sentence"].lower()

    # FR-07 structural gate rejects mismatched product_id or cross-product evidence_id
    with pytest.raises(ValueError, match="product_id mismatch"):
        format_reason("wrong-product", explained["reasons"][0]["evidence_id"], top["product"], explained["reasons"][0]["attribute"])

    # FR-15 179/180/181-day staleness boundary
    sample_ev = top["product"]["evidence"][0]
    checked = date.fromisoformat(sample_ev["checked_on"])
    single_attr = {"product": top["product"], "matched_attributes": [sample_ev["supported_attribute"]]}
    assert explain_recommendation(single_attr, checked + timedelta(days=179))["evidence_rows"][0]["outdated"] is False
    assert explain_recommendation(single_attr, checked + timedelta(days=180))["evidence_rows"][0]["outdated"] is False
    assert explain_recommendation(single_attr, checked + timedelta(days=181))["evidence_rows"][0]["outdated"] is True

    # FR-09: missing evidence omits reason and marks NOT_VERIFIED
    mutated = deepcopy(products)
    target = next(p for p in mutated if "NOISE_CANCELLING" in p["feature_tags"] and "FOLDABLE" in p["feature_tags"])
    target["evidence"] = [ev for ev in target["evidence"] if ev["supported_attribute"] != "NOISE_CANCELLING"]
    req_fr09, _ = build_request(budget_raw="500", features=["NOISE_CANCELLING", "FOLDABLE"])
    res_fr09 = Recommender([target], WEIGHTS).recommend(req_fr09.to_recommender_prefs())[0]
    assert res_fr09["match_summary"]["NOISE_CANCELLING"] == NOT_VERIFIED
    assert res_fr09["match_summary"]["FOLDABLE"] == MET
    assert [r["attribute"] for r in explain_recommendation(res_fr09, today)["reasons"]] == ["FOLDABLE"]

    # §4.2: SPEC is preferred over REVIEW_EXCERPT even when REVIEW_EXCERPT appears first
    spec_target = deepcopy(target)
    spec_ev = next(ev for ev in spec_target["evidence"] if ev["supported_attribute"] == "FOLDABLE")
    spec_target["evidence"].insert(
        0,
        {
            "evidence_id": "review-fold-first",
            "supported_attribute": "FOLDABLE",
            "factual_claim": "Reviewer says it folds easily.",
            "evidence_kind": "REVIEW_EXCERPT",
            "source_name": "ReviewBlog",
            "source_url": "https://example.com/review",
            "checked_on": spec_ev["checked_on"],
        },
    )
    res_spec = Recommender([spec_target], WEIGHTS).recommend(req_fr09.to_recommender_prefs())[0]
    assert explain_recommendation(res_spec, today)["reasons"][0]["evidence_id"] == spec_ev["evidence_id"]
