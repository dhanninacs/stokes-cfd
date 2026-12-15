"""`stokes.mesh.grade`: good, acceptable or poor for each worst value, and what to do."""

from __future__ import annotations

from typing import Any

import pytest

from stokes.mesh.grade import grade_of, grades


def rows(**quality: Any) -> dict[str, dict[str, Any]]:
    return {m["key"]: m for m in grades(quality)["metrics"]}


@pytest.mark.parametrize(
    ("value", "word"), [(None, "unknown"), (60, "good"), (65, "acceptable"), (70.1, "poor")]
)
def test_the_three_words(value: float | None, word: str) -> None:
    assert grade_of(value, 60.0, 70.0) == word


def test_the_project_s_own_limit_is_the_upper_bar() -> None:
    found = rows(max_non_ortho=66.0, thresholds={"max_non_ortho": 65.0, "max_skewness": 4.0})
    assert found["non_ortho"]["grade"] == "poor" and found["non_ortho"]["limit"] == 65.0
    strict = rows(max_non_ortho=50.0, thresholds={"max_non_ortho": 40.0})
    assert strict["non_ortho"]["grade"] == "poor" and strict["non_ortho"]["good"] == 40.0


def test_advice_is_for_a_poor_metric_only() -> None:
    found = rows(max_non_ortho=10.0, avg_non_ortho=3.0, max_skewness=9.0, max_aspect_ratio=5.0)
    assert found["skewness"]["advice"] != "" and found["non_ortho"]["advice"] == ""
    assert found["non_ortho"]["average"] == 3.0 and found["skewness"]["average"] is None


def test_the_overall_word_is_the_worst_and_unmeasured_is_never_good() -> None:
    fine = {"max_non_ortho": 10.0, "max_skewness": 0.5, "max_aspect_ratio": 3.0}
    assert grades(fine)["overall"] == "good"
    assert grades({**fine, "max_aspect_ratio": 400.0})["overall"] == "acceptable"
    assert grades({**fine, "max_aspect_ratio": None})["overall"] == "unknown"
    assert grades({})["overall"] == "unknown"
    assert grades({**fine, "max_skewness": float("nan")})["overall"] == "unknown"


def test_a_negative_volume_is_poor_whatever_else_is_good() -> None:
    found = grades(
        {
            "max_non_ortho": 1.0,
            "max_skewness": 0.1,
            "max_aspect_ratio": 1.0,
            "negative_volume_cells": 3,
        }
    )
    assert found["overall"] == "poor" and found["negative_volume_cells"] == 3
    assert "negative volume" in found["advice"]
