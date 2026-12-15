"""Fixtures for Home Assistant tests."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations."""
    return


@pytest.fixture
def area(hass: HomeAssistant) -> ar.AreaEntry:
    return ar.async_get(hass).async_create("Soggiorno")


def add_sensor(
    hass: HomeAssistant,
    area_id: str | None,
    object_id: str,
    value: str,
    device_class: str = "temperature",
    unit: str = "°C",
    **reg_kwargs,
) -> str:
    """Register a sensor in the entity registry and set its state."""
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "sensor",
        "test",
        object_id,
        suggested_object_id=object_id,
        original_device_class=device_class,
        unit_of_measurement=unit,
        **reg_kwargs,
    )
    if area_id:
        registry.async_update_entity(entry.entity_id, area_id=area_id)
    hass.states.async_set(
        entry.entity_id,
        value,
        {"device_class": device_class, "unit_of_measurement": unit},
    )
    return entry.entity_id
