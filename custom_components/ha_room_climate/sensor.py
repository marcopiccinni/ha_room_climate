"""Sensors: averaged measurements, derived values, mould risk, sources."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ACTIVE_SOURCES, MOLD_RISK
from .coordinator import RoomClimateConfigEntry, RoomClimateCoordinator
from .derived import MOLD_RISK_OPTIONS
from .entity import RoomClimateEntity
from .measurements import MEASUREMENTS

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RoomClimateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors, adding new measurements as they appear in the room."""
    coordinator = entry.runtime_data
    created: set[str] = set()

    @callback
    def _add_new() -> None:
        data = coordinator.data
        if data is None:
            return
        new: list[SensorEntity] = []
        for key, result in data.results.items():
            if key in created or not result.sources:
                continue
            created.add(key)
            new.append(RoomMeasurementSensor(coordinator, key))
        if MOLD_RISK not in created and data.mold_risk is not None:
            created.add(MOLD_RISK)
            new.append(RoomMoldRiskSensor(coordinator))
        if ACTIVE_SOURCES not in created:
            created.add(ACTIVE_SOURCES)
            new.append(RoomActiveSourcesSensor(coordinator))
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class RoomMeasurementSensor(RoomClimateEntity, SensorEntity):
    """Average (or derived value) of one measurement in the room."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset(
        {
            "sources",
            "used",
            "excluded",
            "invalid",
            "median",
            "min",
            "max",
            "spread",
            "threshold",
            "disagreement",
            "computed",
            "computed_vs_measured_delta",
        }
    )

    def __init__(self, coordinator: RoomClimateCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        mtype = MEASUREMENTS[key]
        self._attr_translation_key = key
        self._attr_native_unit_of_measurement = mtype.unit
        self._attr_suggested_display_precision = mtype.precision
        if mtype.entity_device_class:
            self._attr_device_class = SensorDeviceClass(mtype.entity_device_class)

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.data.values.get(self._key)
        return None if value is None else round(value, 2)

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        result = data.results.get(self._key)
        if result is None:
            return {}
        attrs: dict[str, Any] = {
            "sources": [s.entity_id for s in result.sources],
            "used": [s.entity_id for s in result.used],
            "excluded": [
                {
                    "entity_id": s.entity_id,
                    "value": round(s.value, 2),
                    "deviation": round(s.deviation, 2),
                }
                for s in result.excluded
            ],
            "invalid": {
                source_id: reason
                for source_id, reason in data.invalid.items()
                if any(
                    src.measurement == self._key and source_id.split("#", 1)[0] == src.entity_id
                    for src in data.sources
                )
            },
            "median": _r(result.median),
            "min": _r(result.minimum),
            "max": _r(result.maximum),
            "spread": _r(result.spread),
            "threshold": _r(result.threshold),
            "disagreement": result.disagreement,
        }
        if MEASUREMENTS[self._key].derived:
            attrs["computed"] = _r(data.computed.get(self._key))
            attrs["computed_vs_measured_delta"] = data.computed_delta.get(self._key)
        return attrs


class RoomMoldRiskSensor(RoomClimateEntity, SensorEntity):
    """Mould risk from averaged temperature and humidity."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = MOLD_RISK_OPTIONS
    _attr_translation_key = MOLD_RISK

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, MOLD_RISK)

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.mold_risk


class RoomActiveSourcesSensor(RoomClimateEntity, SensorEntity):
    """Number of sources currently used in the averages."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = ACTIVE_SOURCES
    _unrecorded_attributes = frozenset({"total", "excluded", "invalid"})

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, ACTIVE_SOURCES)

    @property
    def native_value(self) -> int:
        data = self.coordinator.data
        return sum(1 for result in data.results.values() for s in result.used if not s.virtual)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {
            "total": len(data.sources),
            "excluded": sum(len(r.excluded) for r in data.results.values()),
            "invalid": dict(data.invalid),
        }


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
