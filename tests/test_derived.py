"""Tests for derived values (reference values from standard tables)."""

from __future__ import annotations

import pytest

from custom_components.ha_room_climate.derived import (
    MOLD_HIGH,
    MOLD_LOW,
    MOLD_MEDIUM,
    absolute_humidity,
    apparent_temperature,
    dew_point,
    mold_risk,
)


@pytest.mark.parametrize(
    ("t", "rh", "expected"),
    [(20.0, 50.0, 9.3), (25.0, 60.0, 16.7), (10.0, 100.0, 10.0), (0.0, 80.0, -3.0)],
)
def test_dew_point(t, rh, expected) -> None:
    assert dew_point(t, rh) == pytest.approx(expected, abs=0.1)


@pytest.mark.parametrize(
    ("t", "rh", "expected"),
    [(20.0, 50.0, 8.6), (25.0, 60.0, 13.8), (30.0, 100.0, 30.4)],
)
def test_absolute_humidity(t, rh, expected) -> None:
    assert absolute_humidity(t, rh) == pytest.approx(expected, abs=0.15)


def test_apparent_temperature() -> None:
    # Humid air feels warmer than dry air at the same temperature.
    assert apparent_temperature(26.0, 80.0) > apparent_temperature(26.0, 30.0)
    assert apparent_temperature(20.0, 50.0) == pytest.approx(19.85, abs=0.1)


@pytest.mark.parametrize(
    ("rh", "expected"), [(45.0, MOLD_LOW), (65.0, MOLD_MEDIUM), (75.0, MOLD_HIGH)]
)
def test_mold_risk(rh, expected) -> None:
    assert mold_risk(20.0, rh) == expected


@pytest.mark.parametrize(("t", "rh"), [(None, 50.0), (20.0, None), (20.0, 0.0), (20.0, 120.0)])
def test_invalid_inputs(t, rh) -> None:
    assert dew_point(t, rh) is None
    assert absolute_humidity(t, rh) is None
    assert apparent_temperature(t, rh) is None
    assert mold_risk(t, rh) is None
