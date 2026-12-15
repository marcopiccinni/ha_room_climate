"""Problem binary sensor: on when a source is excluded or sensors disagree."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RoomClimateConfigEntry, RoomClimateCoordinator
from .entity import RoomClimateEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomClimateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the problem sensor."""
    async_add_entities([RoomProblemSensor(entry.runtime_data)])


class RoomProblemSensor(RoomClimateEntity, BinarySensorEntity):
    """Anomalous sensor in the room."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "anomaly"
    _unrecorded_attributes = frozenset({"problems"})

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "anomaly")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.problems)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"problems": self.coordinator.data.problems}
