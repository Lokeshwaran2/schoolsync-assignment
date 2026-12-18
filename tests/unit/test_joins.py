from __future__ import annotations

import pytest

from app.domain.joins import compute_join_metrics


def test_many_to_one_safe():
    res = compute_join_metrics(
        left_rows=100,
        right_rows=20,
        left_non_empty_rows=100,
        left_matched_rows=98,
        left_unique=False,
        right_unique=True,
        double_counts=False,
    )
    assert res.kind == "many_to_one"
    assert res.match_rate == pytest.approx(0.98)
    assert res.decision == "safe"


def test_double_counts_is_always_unsafe():
    res = compute_join_metrics(
        left_rows=100,
        right_rows=105,
        left_non_empty_rows=100,
        left_matched_rows=100,
        left_unique=False,
        right_unique=False,
        double_counts=True,
    )
    assert res.kind == "many_to_many"
    assert res.decision == "unsafe"


def test_low_match_rate_is_unsafe():
    res = compute_join_metrics(
        left_rows=100,
        right_rows=50,
        left_non_empty_rows=100,
        left_matched_rows=90,
        left_unique=True,
        right_unique=True,
        double_counts=False,
    )
    assert res.kind == "one_to_one"
    assert res.match_rate == pytest.approx(0.90)
    assert res.decision == "unsafe"
