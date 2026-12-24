"""Constants for the Room Climate integration (no Home Assistant imports)."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "ha_room_climate"

EVENT_OUTLIER: Final = f"{DOMAIN}_outlier"

# Options ----------------------------------------------------------------------
CONF_AREA: Final = "area"
CONF_INCLUDE: Final = "include_entities"
CONF_EXCLUDE: Final = "exclude_entities"
# Replaced by CONF_CLIMATE_MODE in options version 1.2 (kept for migration).
CONF_INCLUDE_CLIMATE: Final = "include_climate"
CONF_CLIMATE_MODE: Final = "climate_mode"
CONF_OUTLIER_K: Final = "outlier_k"
CONF_MIN_SENSORS: Final = "min_sensors"
CONF_PERSISTENCE: Final = "persistence_minutes"
CONF_REPAIR_AFTER: Final = "repair_after_minutes"
CONF_STALE: Final = "stale_minutes"
CONF_THRESHOLDS: Final = "thresholds"
CONF_CALIBRATION: Final = "calibration"
CONF_OFFSET: Final = "offset"
CONF_WEIGHT: Final = "weight"
CONF_DERIVED_POLICY: Final = "derived_policy"
CONF_SET_AREA_SENSORS: Final = "set_area_sensors"
CONF_COMPUTED_WEIGHT: Final = "computed_weight"

POLICY_COMBINED: Final = "combined"
POLICY_COMPUTED: Final = "computed"
POLICY_MEASURED: Final = "measured"
DERIVED_POLICIES: Final = [POLICY_COMBINED, POLICY_COMPUTED, POLICY_MEASURED]

# How climate entities (thermostats, radiator valves, air conditioners) are
# treated: averaged with the other sensors, shown apart, or ignored.
CLIMATE_SEPARATE: Final = "separate"
CLIMATE_INCLUDE: Final = "include"
CLIMATE_EXCLUDE: Final = "exclude"
CLIMATE_MODES: Final = [CLIMATE_SEPARATE, CLIMATE_INCLUDE, CLIMATE_EXCLUDE]

DEFAULT_OPTIONS: Final[dict] = {
    CONF_AREA: None,
    CONF_INCLUDE: [],
    CONF_EXCLUDE: [],
    CONF_CLIMATE_MODE: CLIMATE_SEPARATE,
    CONF_OUTLIER_K: 3.5,
    CONF_MIN_SENSORS: 3,
    CONF_PERSISTENCE: 10,
    CONF_REPAIR_AFTER: 30,
    CONF_STALE: 120,
    CONF_THRESHOLDS: {},
    CONF_CALIBRATION: {},
    CONF_DERIVED_POLICY: POLICY_COMBINED,
    CONF_COMPUTED_WEIGHT: 1.0,
    CONF_SET_AREA_SENSORS: False,
}

# Hysteresis applied to the outlier threshold before a source comes back.
HYSTERESIS: Final = 0.7

# Periodic re-evaluation (staleness, persistence timers, repairs).
EVALUATE_INTERVAL_SECONDS: Final = 60

# Integrations whose sensors are themselves aggregates: never used as sources.
AGGREGATE_PLATFORMS: Final = frozenset(
    {
        DOMAIN,
        "group",
        "min_max",
        "statistics",
        "template",
        "filter",
        "derivative",
        "integration",
        "utility_meter",
        "trend",
        "threshold",
        "compensation",
        "mold_indicator",
    }
)

# Climate helpers that read a sensor chosen by the user and may be attached to
# the device of the heater: the sensors of that device are not a thermostat's.
CLIMATE_HELPER_PLATFORMS: Final = frozenset({"generic_thermostat"})

# Virtual source id used for values computed from the averaged temperature
# and humidity (dew point, absolute humidity, apparent temperature).
COMPUTED_SOURCE: Final = "computed"

MOLD_RISK: Final = "mold_risk"
ACTIVE_SOURCES: Final = "active_sources"
USED_SOURCES: Final = "used_sources"

# Status and reason of the sources left out because of the thermostat mode.
STATUS_NOT_USED: Final = "not_used"
REASON_THERMOSTAT: Final = "thermostat"
# Only compared with the others: weight 0, or measured while computed is chosen.
STATUS_COMPARED: Final = "compared"

THERMOSTAT_SETPOINT: Final = "thermostat_setpoint"
THERMOSTAT_OFFSET: Final = "thermostat_offset"
THERMOSTAT_SETPOINT_GAP: Final = "thermostat_setpoint_gap"
THERMOSTAT_KINDS: Final = (THERMOSTAT_SETPOINT, THERMOSTAT_OFFSET, THERMOSTAT_SETPOINT_GAP)
