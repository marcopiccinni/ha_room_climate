"""Tests for measurement classification and unit normalisation."""

from __future__ import annotations

import pytest

from custom_components.ha_room_climate.measurements import (
    APPARENT_TEMPERATURE,
    CO2,
    DEW_POINT,
    HUMIDITY,
    PM25,
    PRESSURE,
    TEMPERATURE,
    UG_M3,
    classify,
    to_canonical,
)


@pytest.mark.parametrize(
    ("device_class", "unit", "kwargs", "expected"),
    [
        ("temperature", "°C", {}, TEMPERATURE),
        ("temperature", "°F", {}, TEMPERATURE),
        ("humidity", "%", {}, HUMIDITY),
        ("carbon_dioxide", "ppm", {}, CO2),
        ("pm25", "µg/m³", {}, PM25),
        ("pm25", UG_M3, {}, PM25),
        ("atmospheric_pressure", "hPa", {}, PRESSURE),
        ("pressure", "inHg", {}, PRESSURE),
        ("temperature", "°C", {"translation_key": "dew_point"}, DEW_POINT),
        ("temperature", "°C", {"entity_id": "sensor.bagno_punto_di_rugiada"}, DEW_POINT),
        ("temperature", "°C", {"name": "Feels like"}, APPARENT_TEMPERATURE),
        ("battery", "%", {}, None),
        (None, "°C", {}, None),
        ("pressure", "psi_bogus", {}, None),
    ],
)
def test_classify(device_class, unit, kwargs, expected) -> None:
    assert classify(device_class, unit, **kwargs) == expected


@pytest.mark.parametrize(
    ("key", "value", "unit", "expected"),
    [
        (TEMPERATURE, 68.0, "°F", 20.0),
        (TEMPERATURE, 293.15, "K", 20.0),
        (TEMPERATURE, 20.0, "°C", 20.0),
        (TEMPERATURE, 20.0, None, 20.0),
        (PRESSURE, 101325.0, "Pa", 1013.25),
        (PRESSURE, 29.92, "inHg", 1013.2),
    ],
)
def test_to_canonical(key, value, unit, expected) -> None:
    assert to_canonical(key, value, unit) == pytest.approx(expected, abs=0.05)


def test_to_canonical_unknown_unit() -> None:
    assert to_canonical(HUMIDITY, 50.0, "g/kg") is None
