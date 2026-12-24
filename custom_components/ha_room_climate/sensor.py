"""Sensors: averaged measurements, derived values, mould risk, sources."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    MAX_LENGTH_STATE_STATE,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .aggregator import STATUS_CANDIDATE, STATUS_USED
from .const import (
    ACTIVE_SOURCES,
    MOLD_RISK,
    THERMOSTAT_KINDS,
    THERMOSTAT_OFFSET,
    THERMOSTAT_SETPOINT,
    USED_SOURCES,
)
from .coordinator import RoomClimateConfigEntry, RoomClimateCoordinator, ThermostatData
from .derived import MOLD_RISK_OPTIONS
from .entity import RoomClimateEntity
from .measurements import MEASUREMENTS, TEMPERATURE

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
        for key in data.details:
            marker = f"{USED_SOURCES}_{key}"
            if marker not in created and _used(data.details[key]):
                created.add(marker)
                new.append(RoomUsedSourcesSensor(coordinator, key))
        if MOLD_RISK not in created and data.mold_risk is not None:
            created.add(MOLD_RISK)
            new.append(RoomMoldRiskSensor(coordinator))
        if ACTIVE_SOURCES not in created:
            created.add(ACTIVE_SOURCES)
            new.append(RoomActiveSourcesSensor(coordinator))
        for entity_id in data.thermostats:
            for kind in THERMOSTAT_KINDS:
                marker = f"{entity_id}|{kind}"
                if marker in created:
                    continue
                created.add(marker)
                new.append(RoomThermostatSensor(coordinator, entity_id, kind))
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
            "thermostats",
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
        if self._key == TEMPERATURE and data.thermostats:
            attrs["thermostats"] = [
                {
                    "entity_id": t.entity_id,
                    "temperature": _r(t.temperature),
                    "setpoint": _r(t.setpoint),
                    "offset": t.offset,
                    "setpoint_gap": t.setpoint_gap,
                    "in_average": t.in_average,
                }
                for t in data.thermostats.values()
            ]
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
    _unrecorded_attributes = frozenset(
        {
            "devices",
            "by_device",
            "entities_used",
            "entities_total",
            "excluded",
            "by_measurement",
        }
    )

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, ACTIVE_SOURCES)

    @property
    def native_value(self) -> int:
        """Physical devices with at least one reading used in the averages."""
        return len(self.coordinator.data.devices_used)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {
            "devices": data.devices_used,
            "by_device": data.by_device,
            "entities_used": data.entities_used,
            "entities_total": len({s.entity_id for s in data.sources}),
            "excluded": sum(len(r.excluded) for r in data.results.values()),
            "by_measurement": data.details,
        }


class RoomUsedSourcesSensor(RoomClimateEntity, SensorEntity):
    """Names of the devices averaged for one measurement."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"count", "used", "not_used"})

    def __init__(self, coordinator: RoomClimateCoordinator, measurement: str) -> None:
        super().__init__(coordinator, f"{USED_SOURCES}_{measurement}")
        self._measurement = measurement
        self._attr_translation_key = self._key

    @property
    def _details(self) -> list[dict[str, Any]]:
        return self.coordinator.data.details.get(self._measurement, [])

    @property
    def native_value(self) -> str | None:
        names = sorted((e["device"] or e["name"] for e in _used(self._details)), key=str.casefold)
        return _join(names) if names else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        used = _used(self._details)
        return {
            "count": len(used),
            "used": used,
            "not_used": [e for e in self._details if e not in used],
        }


class RoomThermostatSensor(RoomClimateEntity, SensorEntity):
    """Setpoint of a thermostat, or how it compares with the room average."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _unrecorded_attributes = frozenset(
        {
            "thermostat",
            "thermostat_temperature",
            "room_temperature",
            "setpoint",
            "setpoint_low",
            "setpoint_high",
            "hvac_mode",
            "hvac_action",
            "in_average",
        }
    )

    def __init__(self, coordinator: RoomClimateCoordinator, entity_id: str, kind: str) -> None:
        super().__init__(coordinator, f"{kind}_{entity_id.split('.', 1)[1]}")
        self._thermostat = entity_id
        self._kind = kind
        self._attr_translation_key = kind
        thermostat = coordinator.data.thermostats.get(entity_id)
        self._attr_translation_placeholders = {
            "thermostat": thermostat.name if thermostat else entity_id
        }
        self._attr_device_class = (
            SensorDeviceClass.TEMPERATURE
            if kind == THERMOSTAT_SETPOINT
            else SensorDeviceClass.TEMPERATURE_DELTA
        )

    @property
    def _data(self) -> ThermostatData | None:
        return self.coordinator.data.thermostats.get(self._thermostat)

    @property
    def native_value(self) -> float | None:
        thermostat = self._data
        if thermostat is None:
            return None
        if self._kind == THERMOSTAT_SETPOINT:
            return _r(thermostat.setpoint)
        if self._kind == THERMOSTAT_OFFSET:
            return thermostat.offset
        return thermostat.setpoint_gap

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        thermostat = self._data
        if thermostat is None:
            return {}
        return {
            "thermostat": thermostat.entity_id,
            "thermostat_temperature": _r(thermostat.temperature),
            "room_temperature": _r(thermostat.room_temperature),
            "setpoint": _r(thermostat.setpoint),
            "setpoint_low": _r(thermostat.setpoint_low),
            "setpoint_high": _r(thermostat.setpoint_high),
            "hvac_mode": thermostat.hvac_mode,
            "hvac_action": thermostat.hvac_action,
            "in_average": thermostat.in_average,
        }


def _used(details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sources in the average: a candidate outlier still is."""
    return [e for e in details if e["status"] in (STATUS_USED, STATUS_CANDIDATE)]


def _join(names: list[str]) -> str:
    """Comma separated names, cut to the maximum length of a state."""
    text = ", ".join(names)
    shown = len(names)
    while len(text) > MAX_LENGTH_STATE_STATE and shown > 1:
        shown -= 1
        text = f"{', '.join(names[:shown])}, +{len(names) - shown}"
    return text[:MAX_LENGTH_STATE_STATE]


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
