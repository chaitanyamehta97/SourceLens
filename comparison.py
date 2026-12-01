"""Side-by-side comparison data for the UI (W13, FR-11): pure functions, no Streamlit.

FR-11  two or three displayed products show the same fields side by side;
       a value the catalog does not have reads "not available", never a guess
FR-18  the price in the comparison carries its basis, date and note
FR-09  a value the product claims without same-product evidence is
       marked "(not verified)"
SEC-02 source links reuse evidence_panel.safe_link (http/https only)
"""

from evidence_panel import safe_link
from preferences import feature_options, label
from price_note import format_price, price_caption

NOT_AVAILABLE = "not available"
NOT_VERIFIED_SUFFIX = " (not verified)"
MIN_COMPARE, MAX_COMPARE = 2, 3


def _evidenced(product: dict) -> set:
    return {ev.get("supported_attribute") for ev in product.get("evidence", [])}


def _cell(text: str, note: str | None = None, links: list | None = None) -> dict:
    return {"text": text, "note": note, "links": links or []}


def _claimed(text: str, attribute: str, product: dict) -> dict:
    """A value the product claims, flagged if no evidence item backs it."""
    if attribute in _evidenced(product):
        return _cell(text)
    return _cell(text + NOT_VERIFIED_SUFFIX)


def _structural(product: dict, field: str, attribute: str) -> dict:
    value = product.get(field)
    if not value:
        return _cell(NOT_AVAILABLE)
    return _claimed(label(value), attribute, product)


def _feature(product: dict, tag: str) -> dict:
    if tag not in product.get("feature_tags", []):
        return _cell(NOT_AVAILABLE)
    return _claimed("Yes", tag, product)


def _sources(product: dict) -> dict:
    links, seen = [], set()
    for ev in product.get("evidence", []):
        link = safe_link(ev.get("source_url"))
        if link and link[1] not in seen:
            seen.add(link[1])
            links.append(link)
    if not links:
        return _cell(NOT_AVAILABLE)
    count = len(product.get("evidence", []))
    return _cell(f"{count} evidence item{'s' if count != 1 else ''}", links=links)


def comparison_rows(products: list[dict]) -> list[dict]:
    """Rows of {"label", "cells"}; one cell per product, in the order given."""
    if not MIN_COMPARE <= len(products) <= MAX_COMPARE:
        raise ValueError("Compare two or three products.")
    rows = [
        {
            "label": "Price",
            "cells": [_cell(format_price(p), note=price_caption(p)) for p in products],
        },
        {
            "label": "Type",
            "cells": [_structural(p, "type", "TYPE") for p in products],
        },
        {
            "label": "Connection",
            "cells": [_structural(p, "connection", "CONNECTION") for p in products],
        },
    ]
    rows += [
        {"label": label(tag), "cells": [_feature(p, tag) for p in products]}
        for tag in feature_options()
    ]
    rows.append({"label": "Sources", "cells": [_sources(p) for p in products]})
    return rows
