"""Comprehensive unit tests for evidence.py (ADR-0001).

Covers:
  - FR-06: max 3 template sentences per recommendation; budget is never a reason
  - FR-07: structural (product_id, evidence_id) same-product grounding gate
  - FR-08 / SEC-02: safe link / fallback delegation to evidence_panel.evidence_rows
  - FR-09: attributes without backing evidence produce no reason
  - FR-14: deterministic fixed-template formatting with zero outbound network calls
  - FR-15: 180-day staleness boundary (179, 180 -> False; 181 -> True)
  - §4.2: SPEC preferred over REVIEW_EXCERPT for the same attribute

Run from the repo root:
    python -m pytest -v tests/test_evidence.py
"""

import socket
from datetime import date, timedelta

import pytest

from constants import EvidenceKind
from evidence import (
    MAX_REASONS,
    evidence_for,
    explain_recommendation,
    format_reason,
    specs_first,
)
from preferences import label as vocab_label

CHECKED_DATE = date(2026, 11, 7)
TODAY = date(2026, 11, 29)


def make_evidence(
    evidence_id: str,
    attribute: str,
    claim: str = "Verified manufacturer specification.",
    kind: str = EvidenceKind.SPEC,
    source_name: str = "Manufacturer Spec Sheet",
    source_url: str = "https://www.example.com/specs",
    checked_on: str = "2026-11-07",
) -> dict:
    return {
        "evidence_id": evidence_id,
        "supported_attribute": attribute,
        "factual_claim": claim,
        "evidence_kind": kind,
        "source_name": source_name,
        "source_url": source_url,
        "checked_on": checked_on,
    }


def make_product(product_id: str = "test-headphones", evidence: list[dict] | None = None) -> dict:
    if evidence is None:
        evidence = [
            make_evidence("e-type", "TYPE", "Over-ear closed-back design."),
            make_evidence("e-conn", "CONNECTION", "Bluetooth 5.3 wireless connectivity."),
            make_evidence("e-anc", "NOISE_CANCELLING", "Adaptive active noise cancellation."),
            make_evidence("e-mp", "MULTIPOINT", "Connects to two Bluetooth devices at once."),
            make_evidence("e-fold", "FOLDABLE", "Folds flat for travel storage."),
        ]
    return {
        "product_id": product_id,
        "name": "Test Headphones",
        "price_usd": 99.99,
        "evidence": evidence,
    }


# ---------- specs_first & evidence_for (§4.2) ----------


def test_specs_first_sort_key():
    assert specs_first({"evidence_kind": EvidenceKind.SPEC}) is False
    assert specs_first({"evidence_kind": EvidenceKind.REVIEW_EXCERPT}) is True
    assert specs_first({}) is True


def test_evidence_for_filters_by_attribute_and_sorts_specs_first():
    product = make_product(
        evidence=[
            make_evidence("e-rev", "NOISE_CANCELLING", "Reviewer praised ANC.", kind=EvidenceKind.REVIEW_EXCERPT),
            make_evidence("e-other", "FOLDABLE", "Folds flat.", kind=EvidenceKind.SPEC),
            make_evidence("e-spec-1", "NOISE_CANCELLING", "Hybrid ANC.", kind=EvidenceKind.SPEC),
            make_evidence("e-spec-2", "NOISE_CANCELLING", "40dB ANC.", kind=EvidenceKind.SPEC),
        ]
    )
    items = evidence_for(product, "NOISE_CANCELLING")
    assert [ev["evidence_id"] for ev in items] == ["e-spec-1", "e-spec-2", "e-rev"]


def test_evidence_for_returns_empty_when_missing():
    assert evidence_for(make_product(evidence=[]), "NOISE_CANCELLING") == []
    assert evidence_for({"product_id": "no-ev-key"}, "TYPE") == []


# ---------- format_reason (FR-07, FR-14, ADR-0001) ----------


def test_format_reason_uses_fixed_template_and_strips_claim():
    product = make_product(
        evidence=[make_evidence("e-anc", "NOISE_CANCELLING", "  Adaptive ANC.  ")]
    )
    reason = format_reason("test-headphones", "e-anc", product, "NOISE_CANCELLING")
    assert reason == {
        "product_id": "test-headphones",
        "evidence_id": "e-anc",
        "attribute": "NOISE_CANCELLING",
        "sentence": f"{vocab_label('NOISE_CANCELLING')}: Adaptive ANC.",
    }


def test_format_reason_rejects_mismatched_product_id():
    product = make_product()
    with pytest.raises(ValueError, match="product_id mismatch"):
        format_reason("other-product", "e-type", product, "TYPE")


def test_format_reason_rejects_unknown_or_cross_product_evidence_id():
    product = make_product()
    with pytest.raises(ValueError, match="same-product evidence"):
        format_reason("test-headphones", "other-product-e1", product, "TYPE")


def test_format_reason_rejects_evidence_for_different_attribute():
    product = make_product()
    # e-type exists on the product, but supports TYPE rather than FOLDABLE
    with pytest.raises(ValueError, match="same-product evidence"):
        format_reason("test-headphones", "e-type", product, "FOLDABLE")


@pytest.mark.parametrize("bad_claim", ["", "   ", None])
def test_format_reason_rejects_empty_factual_claim(bad_claim):
    product = make_product(
        evidence=[make_evidence("e-empty", "TYPE", claim=bad_claim)]
    )
    with pytest.raises(ValueError, match="factual_claim is empty"):
        format_reason("test-headphones", "e-empty", product, "TYPE")


# ---------- explain_recommendation (FR-06, FR-07, FR-09, FR-14, FR-15, §4.2) ----------


def test_explain_recommendation_caps_at_three_reasons_preserving_order():
    product = make_product()
    result = {
        "product": product,
        "matched_attributes": ["TYPE", "CONNECTION", "NOISE_CANCELLING", "MULTIPOINT", "FOLDABLE"],
    }
    explained = explain_recommendation(result, TODAY)

    assert len(explained["reasons"]) == MAX_REASONS == 3
    assert [r["attribute"] for r in explained["reasons"]] == ["TYPE", "CONNECTION", "NOISE_CANCELLING"]
    assert [r["evidence_id"] for r in explained["reasons"]] == ["e-type", "e-conn", "e-anc"]
    assert len(explained["evidence_rows"]) == 3
    assert [row["attribute"] for row in explained["evidence_rows"]] == ["TYPE", "CONNECTION", "NOISE_CANCELLING"]


def test_explain_recommendation_skips_attributes_without_evidence():
    """FR-09: unsupported attributes are omitted and do not consume the 3-reason budget."""
    product = make_product(
        evidence=[
            make_evidence("e-conn", "CONNECTION", "Bluetooth 5.3."),
            make_evidence("e-fold", "FOLDABLE", "Folds flat."),
        ]
    )
    result = {
        "product": product,
        "matched_attributes": ["NOISE_CANCELLING", "CONNECTION", "MULTIPOINT", "FOLDABLE"],
    }
    explained = explain_recommendation(result, TODAY)

    assert [r["attribute"] for r in explained["reasons"]] == ["CONNECTION", "FOLDABLE"]
    assert [row["attribute"] for row in explained["evidence_rows"]] == ["CONNECTION", "FOLDABLE"]


def test_explain_recommendation_handles_empty_or_missing_matched_attributes():
    product = make_product()
    assert explain_recommendation({"product": product, "matched_attributes": []}, TODAY) == {
        "reasons": [],
        "evidence_rows": [],
    }
    assert explain_recommendation({"product": product}, TODAY) == {
        "reasons": [],
        "evidence_rows": [],
    }


def test_explain_recommendation_prefers_spec_over_review_and_falls_back_to_review():
    product = make_product(
        evidence=[
            make_evidence("e-anc-rev", "NOISE_CANCELLING", "Review ANC.", kind=EvidenceKind.REVIEW_EXCERPT),
            make_evidence("e-anc-spec", "NOISE_CANCELLING", "Spec ANC.", kind=EvidenceKind.SPEC),
            make_evidence("e-fold-rev", "FOLDABLE", "Review foldable.", kind=EvidenceKind.REVIEW_EXCERPT),
        ]
    )
    result = {"product": product, "matched_attributes": ["NOISE_CANCELLING", "FOLDABLE"]}
    explained = explain_recommendation(result, TODAY)

    assert [r["evidence_id"] for r in explained["reasons"]] == ["e-anc-spec", "e-fold-rev"]


@pytest.mark.parametrize(
    ("days_old", "expected_outdated"),
    [
        (0, False),
        (179, False),
        (180, False),
        (181, True),
        (365, True),
    ],
)
def test_explain_recommendation_staleness_boundary(days_old: int, expected_outdated: bool):
    """FR-15: evidence is outdated strictly after 180 days."""
    product = make_product(
        evidence=[make_evidence("e-fold", "FOLDABLE", "Folds flat.", checked_on=CHECKED_DATE.isoformat())]
    )
    result = {"product": product, "matched_attributes": ["FOLDABLE"]}
    explained = explain_recommendation(result, CHECKED_DATE + timedelta(days=days_old))

    assert len(explained["evidence_rows"]) == 1
    assert explained["evidence_rows"][0]["outdated"] is expected_outdated


@pytest.mark.parametrize("unsafe_url", ["javascript:alert(1)", "ftp://example.com/spec", "not-a-url", ""])
def test_explain_recommendation_handles_unsafe_source_url(unsafe_url: str):
    """SEC-02 / FR-08: unsafe URLs degrade to link=None in evidence_rows without crashing."""
    product = make_product(
        evidence=[make_evidence("e-fold", "FOLDABLE", "Folds flat.", source_url=unsafe_url)]
    )
    result = {"product": product, "matched_attributes": ["FOLDABLE"]}
    explained = explain_recommendation(result, TODAY)

    assert len(explained["reasons"]) == 1
    assert explained["evidence_rows"][0]["link"] is None


def test_explain_recommendation_is_deterministic_and_makes_no_network_calls(monkeypatch):
    """FR-14 / ADR-0001: fixed templates only, deterministic, zero outbound network."""
    calls = []

    def block_network(self, address, *args, **kwargs):
        calls.append(address)
        raise OSError("network blocked in test")

    monkeypatch.setattr(socket.socket, "connect", block_network)
    monkeypatch.setattr(socket.socket, "connect_ex", block_network)

    result = {
        "product": make_product(),
        "matched_attributes": ["CONNECTION", "NOISE_CANCELLING", "MULTIPOINT"],
    }
    first = explain_recommendation(result, TODAY)
    second = explain_recommendation(result, TODAY)

    assert first == second
    assert calls == []
