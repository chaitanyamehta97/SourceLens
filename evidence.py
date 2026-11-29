"""Domain layer: evidence-backed reasons and explanations (ADR-0001).

FR-06  at most 3 template sentences per recommendation; budget is never a reason
FR-07  every reason resolves to a (product_id, evidence_id) pair on the same product
FR-09  attributes without evidence produce no reason
FR-14  fixed templates over validated catalog fields only; no LLM or network calls
FR-15  stale-source check (> 180 days) reused from evidence_panel.py
§4.2   a SPEC is preferred over a REVIEW_EXCERPT for the same attribute

Reuses `evidence_panel.py` for URL safety, date parsing, staleness, and panel rows,
and `preferences.label` for human-readable attribute labels — zero duplicated logic.
"""

from datetime import date

from constants import EvidenceKind
from evidence_panel import evidence_rows
from preferences import label as vocab_label

MAX_REASONS = 3                           # FR-06: at most 3 template sentences
REASON_TEMPLATE = "{label}: {claim}"      # ADR-0001 / FR-14: fixed template only


def specs_first(evidence: dict) -> bool:
    """§4.2 sort key: SPEC (False) sorts before REVIEW_EXCERPT (True)."""
    return evidence.get("evidence_kind") != EvidenceKind.SPEC


def evidence_for(product: dict, attribute: str) -> list[dict]:
    """All same-product evidence items backing `attribute`, specs first (§4.2)."""
    matching = [
        ev for ev in product.get("evidence", [])
        if ev.get("supported_attribute") == attribute
    ]
    return sorted(matching, key=specs_first)


def format_reason(product_id: str, evidence_id: str, product: dict, attribute: str) -> dict:
    """FR-07 structural gate: cannot build a reason without a valid (product_id, evidence_id) pair."""
    if product.get("product_id") != product_id:
        raise ValueError("product_id mismatch")
    item = next(
        (ev for ev in product.get("evidence", [])
         if ev.get("evidence_id") == evidence_id and ev.get("supported_attribute") == attribute),
        None,
    )
    if item is None:
        raise ValueError("evidence_id does not resolve to same-product evidence for attribute")

    claim = (item.get("factual_claim") or "").strip()
    if not claim:
        raise ValueError("factual_claim is empty")

    return {
        "product_id": product_id,
        "evidence_id": evidence_id,
        "attribute": attribute,
        "sentence": REASON_TEMPLATE.format(label=vocab_label(attribute), claim=claim),
    }


def explain_recommendation(result: dict, today: date) -> dict:
    """FR-06 / FR-07 / FR-09 / FR-14 / FR-15: attach up to 3 grounded reasons and panel rows.

    Takes one result dict from Recommender.recommend() (`product`, `matched_attributes`, ...)
    and returns:
      - `reasons`: list of up to 3 dicts ({product_id, evidence_id, attribute, sentence})
      - `evidence_rows`: matching display rows built by `evidence_panel.evidence_rows()`
    Budget is never in `matched_attributes`, so it can never become a reason (FR-06, FR-18).
    """
    product = result["product"]
    product_id = product["product_id"]
    reasons = []
    used_attributes = []

    for attribute in result.get("matched_attributes", []):
        backing = evidence_for(product, attribute)
        if not backing:  # FR-09: no evidence -> omit reason
            continue

        best = backing[0]
        reasons.append(format_reason(product_id, best["evidence_id"], product, attribute))
        used_attributes.append(attribute)

        if len(reasons) == MAX_REASONS:
            break

    return {
        "reasons": reasons,
        "evidence_rows": evidence_rows(product, used_attributes, today),
    }



