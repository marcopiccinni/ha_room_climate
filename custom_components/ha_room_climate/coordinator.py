"""Room coordinator: source discovery, live aggregation, events and repairs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .aggregator import (
    KIND_AGREEMENT,
    KIND_CLEARED,
    KIND_DETECTED,
    KIND_DISAGREEMENT,
    STATUS_OUTLIER,
    AggregateResult,
    OutlierParams,
    OutlierTracker,
    Reading,
    weighted_mean,
)
from .const import (
    AGGREGATE_PLATFORMS,
    CLIMATE_EXCLUDE,
    CLIMATE_HELPER_PLATFORMS,
    CLIMATE_INCLUDE,
    COMPUTED_SOURCE,
    CONF_AREA,
    CONF_CALIBRATION,
    CONF_CLIMATE_MODE,
    CONF_COMPUTED_WEIGHT,
    CONF_DERIVED_POLICY,
    CONF_EXCLUDE,
    CONF_INCLUDE,
    CONF_MIN_SENSORS,
    CONF_OFFSET,
    CONF_OUTLIER_K,
    CONF_PERSISTENCE,
    CONF_REPAIR_AFTER,
    CONF_SET_AREA_SENSORS,
    CONF_STALE,
    CONF_THRESHOLDS,
    CONF_WEIGHT,
    DEFAULT_OPTIONS,
    DOMAIN,
    EVALUATE_INTERVAL_SECONDS,
    EVENT_OUTLIER,
    HYSTERESIS,
    POLICY_COMPUTED,
    POLICY_MEASURED,
    REASON_THERMOSTAT,
    STATUS_COMPARED,
    STATUS_NOT_USED,
)
from .derived import CALCULATORS, mold_risk
from .measurements import (
    HUMIDITY,
    MEASUREMENTS,
    TEMPERATURE,
    classify,
    names_thermostat,
    to_canonical,
)

_LOGGER = logging.getLogger(__name__)

# Attributes of climate entities holding what they measure.
CLIMATE_ATTRIBUTES = {TEMPERATURE: "current_temperature", HUMIDITY: "current_humidity"}

type RoomClimateConfigEntry = ConfigEntry[RoomClimateCoordinator]


@dataclass(frozen=True, slots=True)
class Source:
    """A source entity (or an attribute of a climate entity)."""

    entity_id: str
    measurement: str
    attribute: str | None = None
    manual: bool = False
    device_id: str | None = None

    @property
    def source_id(self) -> str:
        """Id used in readings: entity id, plus the attribute for climates."""
        return f"{self.entity_id}#{self.attribute}" if self.attribute else self.entity_id


@dataclass(slots=True)
class ThermostatData:
    """A climate entity of the room compared with the room average."""

    entity_id: str
    name: str
    temperature: float | None = None
    setpoint: float | None = None
    setpoint_low: float | None = None
    setpoint_high: float | None = None
    hvac_mode: str | None = None
    hvac_action: str | None = None
    in_average: bool = False
    # Room average without this thermostat's own reading.
    room_temperature: float | None = None

    @property
    def offset(self) -> float | None:
        """Thermostat reading minus the room: > 0 means it reads warmer."""
        if self.temperature is None or self.room_temperature is None:
            return None
        return round(self.temperature - self.room_temperature, 2)

    @property
    def setpoint_gap(self) -> float | None:
        """Setpoint minus the room: > 0 means the room is below the setpoint."""
        if self.setpoint is None or self.room_temperature is None:
            return None
        return round(self.setpoint - self.room_temperature, 2)


@dataclass(slots=True)
class RoomData:
    """Snapshot published to the entities."""

    values: dict[str, float | None] = field(default_factory=dict)
    results: dict[str, AggregateResult] = field(default_factory=dict)
    computed: dict[str, float | None] = field(default_factory=dict)
    computed_delta: dict[str, float | None] = field(default_factory=dict)
    mold_risk: str | None = None
    sources: list[Source] = field(default_factory=list)
    invalid: dict[str, str] = field(default_factory=dict)
    thermostats: dict[str, ThermostatData] = field(default_factory=dict)
    # Per measurement: one entry per source with name, device, value, status.
    details: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    devices_used: list[str] = field(default_factory=list)
    # One entry per device used, tagged with the measurements it provides.
    by_device: list[dict[str, Any]] = field(default_factory=list)
    entities_used: int = 0

    @property
    def problems(self) -> list[dict[str, Any]]:
        """Excluded sources and disagreements, across measurements."""
        out: list[dict[str, Any]] = []
        for key, result in self.results.items():
            out.extend(
                {
                    "measurement": key,
                    "entity_id": s.entity_id,
                    "value": round(s.value, 2),
                    "deviation": round(s.deviation, 2),
                    "type": "outlier",
                }
                for s in result.excluded
            )
            if result.disagreement:
                out.append(
                    {
                        "measurement": key,
                        "type": "disagreement",
                        "spread": round(result.spread or 0, 2),
                    }
                )
        return out


def _option(entry: ConfigEntry, key: str) -> Any:
    return entry.options.get(key, DEFAULT_OPTIONS[key])


class RoomClimateCoordinator(DataUpdateCoordinator[RoomData]):
    """Aggregates the climate sources of one room."""

    config_entry: RoomClimateConfigEntry

    def __init__(self, hass: HomeAssistant, entry: RoomClimateConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=None,
            always_update=True,
        )
        self.room_name = entry.title
        self.area_id: str | None = _option(entry, CONF_AREA)
        self.sources: list[Source] = []
        self.thermostats: list[str] = []
        # Readings of thermostats left out because of the thermostat mode.
        self.not_used: list[Source] = []
        self._trackers: dict[str, OutlierTracker] = {}
        self._issues: set[str] = set()
        self._unsub_state: Callable[[], None] | None = None
        self._unsubs: list[Callable[[], None]] = []
        self._area_sensors_set = False
        self._calibration: dict[str, dict[str, float]] = _option(entry, CONF_CALIBRATION)
        self._stale_seconds = float(_option(entry, CONF_STALE)) * 60
        self._repair_after = float(_option(entry, CONF_REPAIR_AFTER)) * 60
        self._policy: str = _option(entry, CONF_DERIVED_POLICY)
        self._computed_weight = float(_option(entry, CONF_COMPUTED_WEIGHT))
        self._resolve_debouncer = Debouncer(
            hass,
            _LOGGER,
            cooldown=2,
            immediate=False,
            function=self._async_resolve_and_refresh,
        )

    # Parameters -----------------------------------------------------------

    def _params(self, key: str) -> OutlierParams:
        mtype = MEASUREMENTS[key]
        thresholds: dict[str, float] = _option(self.config_entry, CONF_THRESHOLDS)
        return OutlierParams(
            abs_threshold=float(thresholds.get(key, mtype.abs_threshold)),
            k=float(_option(self.config_entry, CONF_OUTLIER_K)),
            min_sensors=int(_option(self.config_entry, CONF_MIN_SENSORS)),
            persistence=float(_option(self.config_entry, CONF_PERSISTENCE)) * 60,
            hysteresis=HYSTERESIS,
            enabled=mtype.outlier_detection,
        )

    def _tracker(self, key: str) -> OutlierTracker:
        if key not in self._trackers:
            self._trackers[key] = OutlierTracker(self._params(key))
        return self._trackers[key]

    # Lifecycle ------------------------------------------------------------

    async def async_start(self) -> None:
        """Discover sources, subscribe to changes and compute once."""
        self._resolve_sources()
        self._subscribe_states()
        self._unsubs.append(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._handle_registry_event
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, self._handle_registry_event
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass,
                self._handle_interval,
                timedelta(seconds=EVALUATE_INTERVAL_SECONDS),
            )
        )
        self._recompute()

    @callback
    def async_stop(self) -> None:
        """Remove listeners. Repair issues are left for async_remove."""
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._resolve_debouncer.async_cancel()

    @callback
    def async_clear_issues(self) -> None:
        """Delete every repair issue created for this room."""
        for issue_id in list(self._issues):
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self._issues.clear()
        # Issues may survive a restart: remove leftovers by prefix too.
        registry = ir.async_get(self.hass)
        prefix = f"{self.config_entry.entry_id}_"
        for domain, issue_id in list(registry.issues):
            if domain == DOMAIN and issue_id.startswith(prefix):
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    async def _async_update_data(self) -> RoomData:
        # Data is pushed with async_set_updated_data; this is only used by a
        # manual refresh.
        return self._compute()

    # Source discovery -----------------------------------------------------

    @callback
    def _resolve_sources(self) -> None:
        hass = self.hass
        ent_reg = er.async_get(hass)
        include: list[str] = _option(self.config_entry, CONF_INCLUDE)
        exclude: set[str] = set(_option(self.config_entry, CONF_EXCLUDE))
        climate_mode: str = _option(self.config_entry, CONF_CLIMATE_MODE)

        candidates: dict[str, bool] = {}
        if self.area_id:
            for entry in ent_reg.entities.values():
                if entry.domain not in ("sensor", "climate"):
                    continue
                if entry.disabled_by or entry.hidden_by:
                    continue
                if er.async_get_effective_area_id(hass, entry) != self.area_id:
                    continue
                candidates[entry.entity_id] = False
        for entity_id in include:
            candidates[entity_id] = True

        # Thermostats often expose their readings as plain sensors too: those
        # follow the thermostat mode like the climate entity itself, even when
        # the climate entity is disabled.
        climates_by_device: dict[str, list[str]] = {}
        for entry in ent_reg.entities.values():
            if (
                entry.domain == "climate"
                and entry.device_id
                and entry.platform not in CLIMATE_HELPER_PLATFORMS
            ):
                climates_by_device.setdefault(entry.device_id, []).append(entry.entity_id)

        sources: list[Source] = []
        not_used: list[Source] = []
        thermostats: list[str] = []
        seen_device_measure: set[tuple[str, str]] = set()
        for entity_id, manual in sorted(candidates.items(), key=lambda i: not i[1]):
            if entity_id in exclude:
                continue
            reg = ent_reg.async_get(entity_id)
            if reg is not None and not manual:
                if reg.platform in AGGREGATE_PLATFORMS:
                    continue
                # Internal device sensors (chip temperature, ...) are
                # diagnostic and say nothing about the room.
                if reg.entity_category is not None:
                    continue
            if reg is not None and reg.platform == DOMAIN:
                continue
            domain = entity_id.split(".", 1)[0]
            device_id = reg.device_id if reg else None
            if domain == "climate":
                if climate_mode != CLIMATE_EXCLUDE:
                    thermostats.append(entity_id)
                (sources if climate_mode == CLIMATE_INCLUDE else not_used).extend(
                    Source(entity_id, key, attribute, manual, device_id)
                    for key, attribute in CLIMATE_ATTRIBUTES.items()
                )
                continue
            key = self._classify(entity_id, reg)
            if key is None:
                continue
            if (
                not manual
                and climate_mode != CLIMATE_INCLUDE
                and (device_id in climates_by_device or self._named_thermostat(entity_id, reg))
            ):
                not_used.append(Source(entity_id, key, None, manual, device_id))
                continue
            # In the average the climate entity already provides this reading:
            # do not count the thermostat twice.
            if not manual and any(
                climate in candidates
                and climate not in exclude
                and self._climate_provides(climate, key)
                for climate in (
                    climates_by_device.get(device_id)
                    or self._twin_climates(entity_id, reg, climates_by_device)
                )
            ):
                continue
            # The same physical device exposed twice (e.g. through two
            # bridges) would be counted twice: keep the first one.
            if reg is not None and reg.device_id and not manual:
                marker = (reg.device_id, key)
                if marker in seen_device_measure:
                    continue
                seen_device_measure.add(marker)
            sources.append(Source(entity_id, key, None, manual, device_id))

        if sources != self.sources or thermostats != self.thermostats:
            _LOGGER.debug("%s: sources %s, thermostats %s", self.room_name, sources, thermostats)
        self.sources = sources
        self.thermostats = thermostats
        self.not_used = not_used

    def _named_thermostat(self, entity_id: str, reg: er.RegistryEntry | None) -> bool:
        """Whether a sensor belongs to a thermostat, judging by its device.

        The climate entity may be on another device (e.g. of a second
        integration) or not exist at all.
        """
        device = (
            dr.async_get(self.hass).async_get(reg.device_id) if reg and reg.device_id else None
        )
        if device is not None:
            return names_thermostat(device.name_by_user, device.name, device.model)
        return names_thermostat(
            entity_id.split(".", 1)[1], *((reg.name, reg.original_name) if reg else ())
        )

    def _twin_climates(
        self,
        entity_id: str,
        reg: er.RegistryEntry | None,
        climates_by_device: dict[str, list[str]],
    ) -> list[str]:
        """Climates of a thermostat split in two devices with the same name."""
        if reg is None or not reg.device_id or not self._named_thermostat(entity_id, reg):
            return []
        dev_reg = dr.async_get(self.hass)

        def _name(device_id: str) -> str:
            device = dev_reg.async_get(device_id)
            return ((device.name_by_user or device.name or "") if device else "").casefold()

        own_name = _name(reg.device_id)
        return [
            climate
            for device_id, climates in climates_by_device.items()
            if own_name and _name(device_id) == own_name
            for climate in climates
        ]

    def _climate_provides(self, entity_id: str, key: str) -> bool:
        """Whether a climate entity reports this measurement.

        While it has no state (start-up, unavailable) assume it does.
        """
        attribute = CLIMATE_ATTRIBUTES.get(key)
        if attribute is None:
            return False
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return True
        return state.attributes.get(attribute) is not None

    def _classify(self, entity_id: str, reg: er.RegistryEntry | None) -> str | None:
        state = self.hass.states.get(entity_id)
        device_class = None
        unit = None
        if state is not None:
            device_class = state.attributes.get(ATTR_DEVICE_CLASS)
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if reg is not None:
            device_class = device_class or reg.device_class or reg.original_device_class
            unit = unit or reg.unit_of_measurement
        return classify(
            device_class,
            unit,
            entity_id=entity_id,
            name=(reg.name or reg.original_name) if reg else None,
            translation_key=reg.translation_key if reg else None,
        )

    @callback
    def _subscribe_states(self) -> None:
        if self._unsub_state:
            self._unsub_state()
        entity_ids = sorted({s.entity_id for s in self.sources} | set(self.thermostats))
        self._unsub_state = async_track_state_change_event(
            self.hass, entity_ids, self._handle_state_event
        )

    async def _async_resolve_and_refresh(self) -> None:
        old = (self.sources, self.thermostats)
        self._resolve_sources()
        if old != (self.sources, self.thermostats):
            self._subscribe_states()
        self._recompute()

    # Event handlers -------------------------------------------------------

    @callback
    def _handle_state_event(self, _event: Event) -> None:
        self._recompute()

    @callback
    def _handle_registry_event(self, _event: Event) -> None:
        self.hass.async_create_task(self._resolve_debouncer.async_call(), eager_start=True)

    @callback
    def _handle_interval(self, _now: Any) -> None:
        # Re-run discovery too: sensors that had no state (and therefore no
        # device class) at start-up are picked up once they report.
        old = (self.sources, self.thermostats)
        self._resolve_sources()
        if old != (self.sources, self.thermostats):
            self._subscribe_states()
        self._recompute()

    # Computation ----------------------------------------------------------

    @callback
    def _recompute(self) -> None:
        data = self._compute()
        self.async_set_updated_data(data)
        self._maybe_set_area_sensors()

    def _read(self, source: Source, now: float) -> tuple[float | None, str | None]:
        """Return (canonical value, reason it is invalid)."""
        state = self.hass.states.get(source.entity_id)
        if state is None:
            return None, "missing"
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None, state.state
        if source.attribute:
            raw = state.attributes.get(source.attribute)
            unit = (
                self.hass.config.units.temperature_unit
                if source.measurement == TEMPERATURE
                else "%"
            )
        else:
            raw = state.state
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if raw is None:
            return None, "no_value"
        try:
            value = float(raw)
        except TypeError, ValueError:
            return None, "not_numeric"
        if self._stale_seconds > 0 and now - state.last_reported_timestamp > self._stale_seconds:
            return None, "stale"
        canonical = to_canonical(source.measurement, value, unit)
        if canonical is None:
            return None, "unit"
        calibration = self._calibration.get(source.entity_id, {})
        return canonical + float(calibration.get(CONF_OFFSET, 0.0)), None

    def _weight(self, entity_id: str) -> float:
        return float(self._calibration.get(entity_id, {}).get(CONF_WEIGHT, 1.0))

    def _compute(self) -> RoomData:
        now = time.time()
        data = RoomData(sources=list(self.sources))
        readings: dict[str, list[Reading]] = {}
        for source in self.sources:
            value, reason = self._read(source, now)
            source_id = source.source_id
            if reason is not None:
                data.invalid[source_id] = reason
                readings.setdefault(source.measurement, [])
                continue
            readings.setdefault(source.measurement, []).append(
                Reading(source_id, value, self._weight(source.entity_id))
            )

        # Primary measurements first.
        for key, items in readings.items():
            if MEASUREMENTS[key].derived:
                continue
            self._apply(data, key, self._tracker(key).evaluate(items, now))

        temperature = data.values.get(TEMPERATURE)
        humidity = data.values.get(HUMIDITY)

        # Derived quantities.
        for key, calculator in CALCULATORS.items():
            computed = calculator(temperature, humidity)
            data.computed[key] = computed
            measured = readings.get(key, [])
            if not measured and computed is None:
                if key in readings:
                    self._apply(data, key, self._tracker(key).evaluate([], now))
                continue
            if self._policy == POLICY_COMPUTED or not measured:
                items = (
                    []
                    if computed is None
                    else [Reading(COMPUTED_SOURCE, computed, 1.0, virtual=True)]
                )
                if not measured:
                    result = self._tracker(key).evaluate(items, now)
                else:
                    # Measured sources are only compared, not averaged in.
                    result = self._tracker(key).evaluate(
                        [*measured, *items] if items else measured, now
                    )
                    result.value = computed
                self._apply(data, key, result)
            elif self._policy == POLICY_MEASURED:
                result = self._tracker(key).evaluate(measured, now)
                self._apply(data, key, result)
            else:
                items = list(measured)
                if computed is not None:
                    items.append(
                        Reading(COMPUTED_SOURCE, computed, self._computed_weight, virtual=True)
                    )
                self._apply(data, key, self._tracker(key).evaluate(items, now))

            measured_used = [
                s.value
                for s in data.results[key].sources
                if not s.virtual and s.status != "outlier"
            ]
            if computed is not None and measured_used:
                data.computed_delta[key] = round(
                    sum(measured_used) / len(measured_used) - computed, 2
                )
            else:
                data.computed_delta[key] = None

        data.mold_risk = mold_risk(temperature, humidity)
        self._compute_thermostats(data, now)
        self._compute_details(data)
        self._handle_repairs(data, now)
        return data

    def _compute_thermostats(self, data: RoomData, now: float) -> None:
        result = data.results.get(TEMPERATURE)
        ent_reg = er.async_get(self.hass)
        for entity_id in self.thermostats:
            state = self.hass.states.get(entity_id)
            reg = ent_reg.async_get(entity_id)
            device_id = reg.device_id if reg else None
            # Its own readings: the climate and the sensors of its device.
            own = {
                s.source_id
                for s in self.sources
                if s.measurement == TEMPERATURE
                and (
                    s.entity_id == entity_id
                    or (device_id and s.device_id == device_id and s.attribute is None)
                )
            }
            thermostat = ThermostatData(
                entity_id=entity_id,
                name=state.name if state else entity_id,
                in_average=bool(own),
            )
            data.thermostats[entity_id] = thermostat
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            thermostat.hvac_mode = state.state
            thermostat.hvac_action = state.attributes.get("hvac_action")
            thermostat.temperature, _ = self._read(
                Source(entity_id, TEMPERATURE, "current_temperature"), now
            )
            unit = self.hass.config.units.temperature_unit

            def _setpoint(attribute: str, attrs=state.attributes, unit=unit) -> float | None:
                try:
                    return to_canonical(TEMPERATURE, float(attrs[attribute]), unit)
                except KeyError, TypeError, ValueError:
                    return None

            thermostat.setpoint_low = _setpoint("target_temp_low")
            thermostat.setpoint_high = _setpoint("target_temp_high")
            thermostat.setpoint = _setpoint("temperature")
            if (
                thermostat.setpoint is None
                and thermostat.setpoint_low is not None
                and thermostat.setpoint_high is not None
            ):
                thermostat.setpoint = (thermostat.setpoint_low + thermostat.setpoint_high) / 2

            # Compare with the other sensors only, never with itself.
            if result is not None:
                others = [
                    Reading(src.entity_id, src.value, src.weight)
                    for src in result.used
                    if src.entity_id not in own
                ]
                thermostat.room_temperature = weighted_mean(others)

    def _compute_details(self, data: RoomData) -> None:
        dev_reg = dr.async_get(self.hass)
        status: dict[tuple[str, str], tuple[str, float]] = {}
        weighted: set[str] = set()
        for key, result in data.results.items():
            # With every weight at 0 the plain mean is used: all of them count.
            if any(info.weight > 0 for info in result.used):
                weighted.add(key)
            for info in result.sources:
                status[(key, info.entity_id)] = (info.status, info.value)

        devices: dict[str, dict[str, Any]] = {}
        entities_used: set[str] = set()
        for source in self.sources:
            source_id = source.source_id
            entry = self._describe(source, dev_reg)
            if source_id in data.invalid:
                entry["status"] = "invalid"
                entry["reason"] = data.invalid[source_id]
            elif (source.measurement, source_id) in status:
                st, value = status[(source.measurement, source_id)]
                compared = (
                    source.measurement in weighted and self._weight(source.entity_id) == 0
                ) or (self._policy == POLICY_COMPUTED and MEASUREMENTS[source.measurement].derived)
                if st == STATUS_OUTLIER:
                    entry["status"] = "excluded"
                else:
                    entry["status"] = STATUS_COMPARED if compared else st
                entry["value"] = round(value, 2)
                if st != STATUS_OUTLIER and not compared:
                    entities_used.add(source.entity_id)
                    device = devices.setdefault(
                        source.device_id or source.entity_id,
                        {
                            "device": entry["device"] or entry["name"],
                            "measurements": [],
                            "entities": [],
                        },
                    )
                    for field_name, item in (
                        ("measurements", source.measurement),
                        ("entities", source.entity_id),
                    ):
                        if item not in device[field_name]:
                            device[field_name].append(item)
            else:
                entry["status"] = "invalid"
            data.details.setdefault(source.measurement, []).append(entry)

        for source in self.not_used:
            if source.attribute and not self._has_attribute(source):
                continue
            entry = self._describe(source, dev_reg)
            entry["status"] = STATUS_NOT_USED
            entry["reason"] = REASON_THERMOSTAT
            data.details.setdefault(source.measurement, []).append(entry)

        data.by_device = sorted(devices.values(), key=lambda d: d["device"].casefold())
        data.devices_used = [d["device"] for d in data.by_device]
        data.entities_used = len(entities_used)

    def _has_attribute(self, source: Source) -> bool:
        state = self.hass.states.get(source.entity_id)
        return state is not None and state.attributes.get(source.attribute) is not None

    def _describe(self, source: Source, dev_reg: dr.DeviceRegistry) -> dict[str, Any]:
        """Entity, name and device of a source, for the attributes."""
        state = self.hass.states.get(source.entity_id)
        device = dev_reg.async_get(source.device_id) if source.device_id else None
        entry: dict[str, Any] = {
            "entity_id": source.entity_id,
            "name": state.name if state else source.entity_id,
            "device": (device.name_by_user or device.name) if device else None,
        }
        if source.attribute:
            entry["attribute"] = source.attribute
        if source.manual:
            entry["manual"] = True
        return entry

    def _apply(self, data: RoomData, key: str, result: AggregateResult) -> None:
        data.results[key] = result
        data.values[key] = result.value
        for transition in result.transitions:
            self._fire(key, transition)

    # Notifications --------------------------------------------------------

    def _fire(self, key: str, transition: Any) -> None:
        entity_id = transition.entity_id
        source_entity = entity_id.split("#", 1)[0] if entity_id else None
        self.hass.bus.async_fire(
            EVENT_OUTLIER,
            {
                "config_entry_id": self.config_entry.entry_id,
                "room": self.room_name,
                "area_id": self.area_id,
                "measurement": key,
                "kind": transition.kind,
                "entity_id": source_entity,
                "value": _round(transition.value),
                "median": _round(transition.median),
                "deviation": _round(transition.deviation),
            },
        )
        if transition.kind in (KIND_DETECTED, KIND_DISAGREEMENT):
            _LOGGER.info(
                "%s: %s %s for %s (value %s, median %s)",
                self.room_name,
                key,
                transition.kind,
                source_entity,
                _round(transition.value),
                _round(transition.median),
            )
        elif transition.kind in (KIND_CLEARED, KIND_AGREEMENT):
            _LOGGER.debug("%s: %s %s for %s", self.room_name, key, transition.kind, source_entity)

    def _issue_id(self, key: str, source_id: str | None) -> str:
        base = f"{self.config_entry.entry_id}_{key}"
        if source_id is None:
            return f"{base}_disagreement"
        return f"{base}_{source_id.replace('#', '_')}"

    def _handle_repairs(self, data: RoomData, now: float) -> None:
        wanted: dict[str, tuple[str, dict[str, str]]] = {}
        for key, result in data.results.items():
            tracker = self._trackers.get(key)
            if tracker is None:
                continue
            for source in result.excluded:
                since = tracker.excluded_since.get(source.entity_id)
                if since is None or now - since < self._repair_after:
                    continue
                entity_id = source.entity_id.split("#", 1)[0]
                state = self.hass.states.get(entity_id)
                wanted[self._issue_id(key, source.entity_id)] = (
                    "outlier",
                    {
                        "room": self.room_name,
                        "measurement": self._label(key),
                        "entity_id": entity_id,
                        "name": (state.name if state else entity_id),
                        "value": f"{source.value:.1f}",
                        "median": f"{result.median:.1f}",
                        "deviation": f"{source.deviation:+.1f}",
                        "unit": MEASUREMENTS[key].unit,
                    },
                )
            since = tracker.disagreement_since
            if result.disagreement and since is not None and now - since >= self._repair_after:
                wanted[self._issue_id(key, None)] = (
                    "disagreement",
                    {
                        "room": self.room_name,
                        "measurement": self._label(key),
                        "spread": f"{result.spread or 0:.1f}",
                        "unit": MEASUREMENTS[key].unit,
                    },
                )

        for issue_id in self._issues - wanted.keys():
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        for issue_id, (translation_key, placeholders) in wanted.items():
            if issue_id in self._issues:
                continue
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=translation_key,
                translation_placeholders=placeholders,
            )
        self._issues = set(wanted)

    def _label(self, key: str) -> str:
        """Human name of a measurement: the name of the room's own sensor."""
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.config_entry.entry_id}_{key}"
        )
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.name if state else key

    # Area sensors ---------------------------------------------------------

    @callback
    def async_platforms_ready(self) -> None:
        """Entities exist now: they can be assigned to the area."""
        self._maybe_set_area_sensors()

    @callback
    def _maybe_set_area_sensors(self) -> None:
        if (
            self._area_sensors_set
            or not self.area_id
            or not _option(self.config_entry, CONF_SET_AREA_SENSORS)
        ):
            return
        ent_reg = er.async_get(self.hass)
        updates: dict[str, str] = {}
        for key, field_name in (
            (TEMPERATURE, "temperature_entity_id"),
            (HUMIDITY, "humidity_entity_id"),
        ):
            entity_id = ent_reg.async_get_entity_id(
                "sensor", DOMAIN, f"{self.config_entry.entry_id}_{key}"
            )
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            updates[field_name] = entity_id
        if not updates:
            return
        area_reg = ar.async_get(self.hass)
        area = area_reg.async_get_area(self.area_id)
        if area is None:
            return
        changes = {k: v for k, v in updates.items() if getattr(area, k) != v}
        if changes:
            try:
                area_reg.async_update(self.area_id, **changes)
            except ValueError as err:
                _LOGGER.warning("Cannot set area sensors for %s: %s", self.room_name, err)
        self._area_sensors_set = len(updates) == 2


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
