"""System checks on the real catalog.json (STP T04 evidence grounding, T08 no network).

T04 runs every combination of type, connection and one feature (128 requests)
through the real loader and recommender, and checks that each reason shown is
backed by an evidence item of the same product for the same attribute (FR-07,
NFR-04). It doubles as the NFR-10 gate: any catalog change that breaks
grounding fails this test.
"""

import itertools
import socket
from pathlib import Path

import pytest

from catalog_loader import load_catalog
from constants import Connection, FeatureTag, ProductType
from recommender import Recommender

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def recommender():
    return Recommender(load_catalog(ROOT / "catalog.json"), ROOT / "weights.json")


def scripted_requests():
    for type_, conn, feature in itertools.product(
        [None, *ProductType.values()],
        [None, *Connection.values()],
        [None, *FeatureTag.values()],
    ):
        prefs = {"budget_usd": "500", "features": [feature] if feature else []}
        if type_:
            prefs["type"] = type_
        if conn:
            prefs["connection"] = conn
        yield prefs
        # the same request with every selection marked must-have
        yield {
            **prefs,
            "must_haves": [k.upper() for k in ("type", "connection") if prefs.get(k)]
            + prefs["features"],
        }


def test_every_displayed_reason_has_same_product_evidence(
    recommender,
):  # T04: FR-07, NFR-04
    requests = list(scripted_requests())
    answered = 0
    for prefs in requests:
        results = recommender.recommend(prefs)
        answered += bool(results)
        for result in results:
            evidenced = {
                e["supported_attribute"] for e in result["product"]["evidence"]
            }
            for attribute in result["matched_attributes"]:
                assert attribute in evidenced, (
                    result["product"]["product_id"],
                    attribute,
                    prefs,
                )
    # not vacuous: most scripted requests must return something to check
    assert answered >= len(requests) // 2, (
        f"only {answered} of {len(requests)} returned results"
    )


def test_no_outbound_network_during_load_and_recommend(monkeypatch):  # T08: FR-14
    calls = []

    def spy(self, address, *args, **kwargs):
        calls.append(address)
        raise OSError("network blocked in test")

    monkeypatch.setattr(socket.socket, "connect", spy)
    monkeypatch.setattr(socket.socket, "connect_ex", spy)
    rec = Recommender(load_catalog(ROOT / "catalog.json"), ROOT / "weights.json")
    for prefs in itertools.islice(scripted_requests(), 40):
        rec.recommend(prefs)
    assert calls == []
