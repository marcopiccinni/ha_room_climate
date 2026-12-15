"""Tests for the robust aggregator and outlier tracker."""

from __future__ import annotations

import pytest

from custom_components.ha_room_climate.aggregator import (
    KIND_AGREEMENT,
    KIND_CLEARED,
    KIND_DETECTED,
    KIND_DISAGREEMENT,
    STATUS_CANDIDATE,
    STATUS_OUTLIER,
    OutlierParams,
    OutlierTracker,
    Reading,
)

PARAMS = OutlierParams(abs_threshold=1.5, persistence=600, hysteresis=0.7)


def readings(*values: float, weights: tuple[float, ...] | None = None) -> list[Reading]:
    weights = weights or (1.0,) * len(values)
    return [
        Reading(f"sensor.s{i}", v, w) for i, (v, w) in enumerate(zip(values, weights, strict=True))
    ]


def test_empty() -> None:
    result = OutlierTracker(PARAMS).evaluate([], 0)
    assert result.value is None
    assert result.sources == []


def test_single_source() -> None:
    result = OutlierTracker(PARAMS).evaluate(readings(21.0), 0)
    assert result.value == 21.0
    assert not result.disagreement


def test_weighted_mean() -> None:
    result = OutlierTracker(PARAMS).evaluate(readings(20.0, 22.0, weights=(3, 1)), 0)
    assert result.value == pytest.approx(20.5)
    assert result.spread == pytest.approx(2.0)


def test_two_sources_never_excluded_but_disagreement_after_persistence() -> None:
    tracker = OutlierTracker(PARAMS)
    result = tracker.evaluate(readings(20.0, 25.0), 0)
    assert result.value == pytest.approx(22.5)
    assert not result.disagreement
    result = tracker.evaluate(readings(20.0, 25.0), 600)
    assert result.disagreement
    assert [t.kind for t in result.transitions] == [KIND_DISAGREEMENT]
    assert result.excluded == []
    result = tracker.evaluate(readings(20.0, 20.5), 700)
    assert not result.disagreement
    assert [t.kind for t in result.transitions] == [KIND_AGREEMENT]


def test_outlier_needs_persistence() -> None:
    tracker = OutlierTracker(PARAMS)
    result = tracker.evaluate(readings(21.0, 21.2, 25.0), 0)
    # Candidate: still used until persistence elapses.
    assert result.value == pytest.approx((21.0 + 21.2 + 25.0) / 3)
    assert result.sources[2].status == STATUS_CANDIDATE
    assert result.transitions == []

    result = tracker.evaluate(readings(21.0, 21.2, 25.0), 599)
    assert result.excluded == []

    result = tracker.evaluate(readings(21.0, 21.2, 25.0), 600)
    assert [s.entity_id for s in result.excluded] == ["sensor.s2"]
    assert result.sources[2].status == STATUS_OUTLIER
    assert result.value == pytest.approx(21.1)
    assert [(t.kind, t.entity_id) for t in result.transitions] == [(KIND_DETECTED, "sensor.s2")]


def test_transient_spike_resets_candidate() -> None:
    tracker = OutlierTracker(PARAMS)
    tracker.evaluate(readings(21.0, 21.2, 25.0), 0)
    tracker.evaluate(readings(21.0, 21.2, 21.3), 300)
    result = tracker.evaluate(readings(21.0, 21.2, 25.0), 700)
    assert result.excluded == []


def test_hysteresis_and_clear() -> None:
    tracker = OutlierTracker(PARAMS)
    tracker.evaluate(readings(21.0, 21.2, 21.1, 25.0), 0)
    result = tracker.evaluate(readings(21.0, 21.2, 21.1, 25.0), 600)
    assert len(result.excluded) == 1
    # Back inside the threshold (1.5) but not inside threshold * 0.7 (1.05).
    result = tracker.evaluate(readings(21.0, 21.2, 21.1, 22.4), 700)
    assert len(result.excluded) == 1
    result = tracker.evaluate(readings(21.0, 21.2, 21.1, 21.9), 800)
    assert result.excluded == []
    assert [t.kind for t in result.transitions] == [KIND_CLEARED]


def test_close_values_never_flagged() -> None:
    # MAD is tiny, but the absolute threshold protects against false positives.
    tracker = OutlierTracker(PARAMS)
    for now in (0, 600, 1200):
        result = tracker.evaluate(readings(21.0, 21.0, 21.0, 21.8), now)
    assert result.excluded == []


def test_widely_scattered_values_exclude_nobody() -> None:
    # No consensus: the MAD is large, so no single source stands out.
    tracker = OutlierTracker(PARAMS)
    values = (15.0, 20.0, 25.0, 30.0)
    tracker.evaluate(readings(*values), 0)
    result = tracker.evaluate(readings(*values), 600)
    assert result.excluded == []
    assert result.value == pytest.approx(22.5)


def test_source_disappearing_clears_exclusion() -> None:
    tracker = OutlierTracker(PARAMS)
    tracker.evaluate(readings(21.0, 21.2, 21.1, 25.0), 0)
    tracker.evaluate(readings(21.0, 21.2, 21.1, 25.0), 600)
    result = tracker.evaluate(readings(21.0, 21.2, 21.1), 700)
    assert [(t.kind, t.entity_id) for t in result.transitions] == [(KIND_CLEARED, "sensor.s3")]
    assert tracker.excluded_since == {}


def test_disabled_detection() -> None:
    tracker = OutlierTracker(OutlierParams(abs_threshold=0, enabled=False))
    tracker.evaluate(readings(10.0, 10.0, 500.0), 0)
    result = tracker.evaluate(readings(10.0, 10.0, 500.0), 10_000)
    assert result.excluded == []
    assert result.value == pytest.approx(520 / 3)


def test_virtual_source_flag_kept() -> None:
    tracker = OutlierTracker(PARAMS)
    result = tracker.evaluate([Reading("computed", 9.3, 1.0, virtual=True)], 0)
    assert result.sources[0].virtual
