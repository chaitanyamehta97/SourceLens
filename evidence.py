"""Domain layer: evidence-backed reasons and explanations (ADR-0001).

FR-06  at most 3 template sentences per recommendation; budget is never a reason
FR-07  every reason resolves to a (product_id, evidence_id) pair on the same product
FR-09  attributes without evidence produce no reason
FR-14  fixed templates over validated catalog fields only; no LLM or network calls
FR-15  stale-source check (> 180 days) reused from evidence_panel.py
FR-05  ranking_sentence() says why each result sits where it does, ties included
§4.2   a SPEC is preferred over a REVIEW_EXCERPT for the same attribute

Reuses `evidence_panel.py` for URL safety, date parsing, staleness, and panel rows,
and `preferences.label` for human-readable attribute labels — zero duplicated logic.
"""

from datetime import date

from constants import EvidenceKind
from evidence_panel import evidence_rows
from preferences import label as vocab_label
from shared import MET

MAX_REASONS = 3                           # FR-06: at most 3 template sentences
MAX_SENTENCES = 3                         # FR-06: ranking sentence + reasons, in total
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


def explain_recommendation(
    result: dict, today: date, max_reasons: int = MAX_REASONS
) -> dict:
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

        if len(reasons) == max_reasons:
            break

    return {
        "reasons": reasons,
        "evidence_rows": evidence_rows(product, used_attributes, today),
    }





# ---------- ranking explanation (FR-05, FR-06; T06 pilot finding) ----------


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _order_clause(results: list[dict], index: int) -> str:
    """Why this result sits above the next one (or below the one before, if last).

    Mirrors recommender.ranking_key: score first, then lower price, then product_id.
    """
    me = results[index]
    if index + 1 < len(results):
        other, other_rank, above = results[index + 1], index + 2, True
    elif index > 0:
        other, other_rank, above = results[index - 1], index, False
    else:
        return ""
    if me["score"] != other["score"]:
        if above:
            return f"ranked above #{other_rank}, which matches fewer preferences"
        return f"#{other_rank} matches more of your preferences"
    if me["product"]["price_usd"] != other["product"]["price_usd"]:
        if above:
            return f"ranked above #{other_rank} because it costs less"
        return f"#{other_rank} costs less"
    return f"tied with #{other_rank} on preferences and price, so listed by name"


def ranking_sentence(results: list[dict], index: int) -> str:
    """One fixed-template sentence: what the result matches and why it is here.

    Counts come from match_summary, not the score, so the sentence stays true
    if weights.json ever moves away from 1.0 per preference.
    """
    result = results[index]
    summary = result.get("match_summary", {})
    met = sum(1 for status in summary.values() if status == MET)
    must_haves = [a for a in result.get("matched_attributes", []) if a not in summary]

    parts = []
    if must_haves:
        parts.append(f"meets your {_plural(len(must_haves), 'must-have')}")
    if summary:
        noun = "other preference" if must_haves else "preference"
        parts.append(f"matches {met} of {_plural(len(summary), noun)} you asked for")
    what = " and ".join(parts) or "within your budget, with no other preferences set"

    clause = _order_clause(results, index)
    return f"Ranked #{index + 1}: {what}" + (f"; {clause}" if clause else "") + "."


def explain_results(results: list[dict], today: date) -> list[dict]:
    """Everything the UI shows to explain each result, from one place.

      - `ranking`: one template sentence (above)
      - `reasons`: evidence-backed reasons, so ranking + reasons <= 3 (FR-06)
      - `evidence_rows`: Sources panel rows for every matched attribute with
        same-product evidence (FR-08), so no matched item loses its source
    """
    explained = []
    for index, result in enumerate(results):
        product = result["product"]
        reasons = explain_recommendation(
            result, today, max_reasons=MAX_SENTENCES - 1
        )["reasons"]
        evidenced = [
            a for a in result.get("matched_attributes", []) if evidence_for(product, a)
        ]
        explained.append(
            {
                "ranking": ranking_sentence(results, index),
                "reasons": reasons,
                "evidence_rows": evidence_rows(product, evidenced, today),
            }
        )
    return explained
