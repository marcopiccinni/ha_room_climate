"""Constants for the Room Climate integration (no Home Assistant imports)."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "ha_room_climate"

EVENT_OUTLIER: Final = f"{DOMAIN}_outlier"

# Options ----------------------------------------------------------------------
CONF_AREA: Final = "area"
CONF_INCLUDE: Final = "include_entities"
CONF_EXCLUDE: Final = "exclude_entities"
CONF_INCLUDE_CLIMATE: Final = "include_climate"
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

DEFAULT_OPTIONS: Final[dict] = {
    CONF_AREA: None,
    CONF_INCLUDE: [],
    CONF_EXCLUDE: [],
    CONF_INCLUDE_CLIMATE: False,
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

# Virtual source id used for values computed from the averaged temperature
# and humidity (dew point, absolute humidity, apparent temperature).
COMPUTED_SOURCE: Final = "computed"

MOLD_RISK: Final = "mold_risk"
ACTIVE_SOURCES: Final = "active_sources"
