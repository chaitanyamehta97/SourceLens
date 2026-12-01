"""Unit tests for comparison.py (FR-11, FR-09, FR-18, SEC-02)."""

import pytest

from comparison import NOT_AVAILABLE, comparison_rows
from price_note import PRICE_NOTE


def product(pid, **overrides):
    base = {
        "product_id": pid,
        "name": pid.title(),
        "price_usd": 99.99,
        "price_basis": "MANUFACTURER_LIST",
        "updated_on": "2026-11-07",
        "type": "IN_EAR",
        "connection": "WIRELESS",
        "feature_tags": ["MICROPHONE"],
        "evidence": [
            {"supported_attribute": a, "source_url": f"https://{pid}.com/specs"}
            for a in ("TYPE", "CONNECTION", "MICROPHONE")
        ],
    }
    return base | overrides


def rows_by_label(products):
    return {row["label"]: row["cells"] for row in comparison_rows(products)}


@pytest.mark.parametrize("count", [0, 1, 4])
def test_only_two_or_three_products(count):
    with pytest.raises(ValueError):
        comparison_rows([product(f"p{i}") for i in range(count)])


def test_every_row_has_one_cell_per_product_in_order():
    products = [product("a"), product("b", price_usd=10.0), product("c")]
    rows = comparison_rows(products)
    assert all(len(r["cells"]) == 3 for r in rows)
    assert [c["text"] for c in rows[0]["cells"]] == ["$99.99", "$10.00", "$99.99"]


def test_same_fields_for_every_product():
    labels = [r["label"] for r in comparison_rows([product("a"), product("b")])]
    assert labels[:3] == ["Price", "Type", "Connection"]
    assert labels[-1] == "Sources"
    assert "Microphone" in labels and "Active noise cancelling" in labels


def test_price_cell_carries_basis_date_and_note():  # FR-18
    note = rows_by_label([product("a"), product("b")])["Price"][0]["note"]
    assert note.startswith("Manufacturer list price · as of Nov 7, 2026")
    assert note.endswith(PRICE_NOTE)


def test_missing_feature_reads_not_available():  # FR-11: never invented
    cells = rows_by_label([product("a"), product("b")])["Active noise cancelling"]
    assert [c["text"] for c in cells] == [NOT_AVAILABLE, NOT_AVAILABLE]


def test_claim_without_evidence_is_marked_not_verified():  # FR-09
    bare = product("b", evidence=[])
    rows = rows_by_label([product("a"), bare])
    assert [c["text"] for c in rows["Microphone"]] == ["Yes", "Yes (not verified)"]
    assert rows["Type"][1]["text"] == "In-ear (not verified)"
    assert rows["Sources"][1]["text"] == NOT_AVAILABLE


def test_missing_structural_value_reads_not_available():
    rows = rows_by_label([product("a"), product("b", connection=None)])
    assert rows["Connection"][1]["text"] == NOT_AVAILABLE


def test_sources_are_safe_and_deduplicated():  # SEC-02
    risky = product("b")
    risky["evidence"].append(
        {"supported_attribute": "TYPE", "source_url": "javascript:alert(1)"}
    )
    cells = rows_by_label([product("a"), risky])["Sources"]
    assert cells[1]["links"] == [("b.com", "https://b.com/specs")]
    assert cells[1]["text"] == "4 evidence items"
