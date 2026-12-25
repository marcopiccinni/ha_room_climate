"""Measurement types, unit normalisation and source classification.

Pure module: no Home Assistant imports, so it can be unit tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

# Measurement keys -------------------------------------------------------------

TEMPERATURE = "temperature"
HUMIDITY = "humidity"
CO2 = "co2"
PM25 = "pm25"
PM10 = "pm10"
VOC = "voc"
VOC_PARTS = "voc_parts"
PRESSURE = "pressure"
ILLUMINANCE = "illuminance"

# Derived quantities (computed from temperature + humidity, and also accepted
# as measured sources when a device already reports them).
DEW_POINT = "dew_point"
ABSOLUTE_HUMIDITY = "absolute_humidity"
APPARENT_TEMPERATURE = "apparent_temperature"


@dataclass(frozen=True, slots=True)
class MeasurementType:
    """Description of one kind of room measurement."""

    key: str
    device_classes: tuple[str, ...]
    unit: str
    # Minimum absolute deviation from the median before a source can be
    # flagged: avoids false positives when all sensors agree closely.
    abs_threshold: float
    precision: int = 1
    outlier_detection: bool = True
    derived: bool = False
    # HA sensor device class used for the aggregated entity.
    entity_device_class: str | None = None
    conversions: dict[str, tuple[float, float]] = field(default_factory=dict)


# unit -> (scale, offset): canonical = value * scale + offset
_PRESSURE_TO_HPA: dict[str, tuple[float, float]] = {
    "hPa": (1.0, 0.0),
    "mbar": (1.0, 0.0),
    "Pa": (0.01, 0.0),
    "kPa": (10.0, 0.0),
    "bar": (1000.0, 0.0),
    "cbar": (10.0, 0.0),
    "inHg": (33.8638866667, 0.0),
    "mmHg": (1.33322387415, 0.0),
    "psi": (68.9475729318, 0.0),
}

# Home Assistant uses the Greek mu (U+03BC); the micro sign (U+00B5) is
# normalised to it in ``normalize_unit``.
UG_M3 = "\u03bcg/m\u00b3"
_MICROGRAMS = {UG_M3: (1.0, 0.0)}

MEASUREMENTS: dict[str, MeasurementType] = {
    m.key: m
    for m in (
        MeasurementType(
            TEMPERATURE,
            ("temperature",),
            "°C",
            abs_threshold=1.5,
            entity_device_class="temperature",
            conversions={
                "°C": (1.0, 0.0),
                "°F": (5 / 9, -32 * 5 / 9),
                "K": (1.0, -273.15),
            },
        ),
        MeasurementType(
            HUMIDITY,
            ("humidity",),
            "%",
            abs_threshold=8.0,
            precision=0,
            entity_device_class="humidity",
            conversions={"%": (1.0, 0.0)},
        ),
        MeasurementType(
            CO2,
            ("carbon_dioxide",),
            "ppm",
            abs_threshold=250.0,
            precision=0,
            entity_device_class="carbon_dioxide",
            conversions={"ppm": (1.0, 0.0)},
        ),
        MeasurementType(
            PM25,
            ("pm25",),
            UG_M3,
            abs_threshold=10.0,
            precision=0,
            entity_device_class="pm25",
            conversions=_MICROGRAMS,
        ),
        MeasurementType(
            PM10,
            ("pm10",),
            UG_M3,
            abs_threshold=15.0,
            precision=0,
            entity_device_class="pm10",
            conversions=_MICROGRAMS,
        ),
        MeasurementType(
            VOC,
            ("volatile_organic_compounds",),
            UG_M3,
            abs_threshold=200.0,
            precision=0,
            entity_device_class="volatile_organic_compounds",
            conversions={**_MICROGRAMS, "mg/m³": (1000.0, 0.0)},
        ),
        MeasurementType(
            VOC_PARTS,
            ("volatile_organic_compounds_parts",),
            "ppb",
            abs_threshold=150.0,
            precision=0,
            entity_device_class="volatile_organic_compounds_parts",
            conversions={"ppb": (1.0, 0.0), "ppm": (1000.0, 0.0)},
        ),
        MeasurementType(
            PRESSURE,
            ("atmospheric_pressure", "pressure"),
            "hPa",
            abs_threshold=3.0,
            entity_device_class="atmospheric_pressure",
            conversions=_PRESSURE_TO_HPA,
        ),
        MeasurementType(
            ILLUMINANCE,
            ("illuminance",),
            "lx",
            abs_threshold=0.0,
            precision=0,
            outlier_detection=False,
            entity_device_class="illuminance",
            conversions={"lx": (1.0, 0.0)},
        ),
        MeasurementType(
            DEW_POINT,
            (),
            "°C",
            abs_threshold=1.5,
            derived=True,
            entity_device_class="temperature",
            conversions={
                "°C": (1.0, 0.0),
                "°F": (5 / 9, -32 * 5 / 9),
                "K": (1.0, -273.15),
            },
        ),
        MeasurementType(
            APPARENT_TEMPERATURE,
            (),
            "°C",
            abs_threshold=2.0,
            derived=True,
            entity_device_class="temperature",
            conversions={
                "°C": (1.0, 0.0),
                "°F": (5 / 9, -32 * 5 / 9),
                "K": (1.0, -273.15),
            },
        ),
        MeasurementType(
            ABSOLUTE_HUMIDITY,
            ("absolute_humidity",),
            "g/m³",
            abs_threshold=1.5,
            precision=1,
            derived=True,
            entity_device_class="absolute_humidity",
            conversions={"g/m³": (1.0, 0.0), "mg/m³": (0.001, 0.0)},
        ),
    )
}

# Measurements that an Area can contribute (all of them, derived included,
# because devices may report their own dew point / absolute humidity).
DEVICE_CLASS_TO_MEASUREMENT: dict[str, str] = {
    dc: m.key for m in MEASUREMENTS.values() for dc in m.device_classes
}

# Temperature-class sensors that are really derived values.
_DERIVED_TEMPERATURE_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (DEW_POINT, re.compile(r"dew[\s_]?point|rugiada|taupunkt|point[\s_]de[\s_]ros", re.I)),
    (
        APPARENT_TEMPERATURE,
        re.compile(
            r"apparent|feels?[\s_]?like|heat[\s_]?index|percepit|wind[\s_]?chill",
            re.I,
        ),
    ),
)


def normalize_unit(unit: str | None) -> str | None:
    """Return a normalised unit string."""
    if unit is None:
        return None
    unit = unit.strip()
    return {
        "\u00b5g/m\u00b3": UG_M3,
        "ug/m\u00b3": UG_M3,
        "ug/m3": UG_M3,
        "C": "°C",
        "F": "°F",
    }.get(unit, unit)


_THERMOSTAT_RE = re.compile(r"thermostat|termostat|\btrv\b", re.IGNORECASE)


def names_thermostat(*names: str | None) -> bool:
    """Whether a device or entity is a thermostat, judging by its names."""
    return any(_THERMOSTAT_RE.search(name.replace("_", " ")) for name in names if name)


def classify(
    device_class: str | None,
    unit: str | None,
    *,
    entity_id: str = "",
    name: str | None = None,
    translation_key: str | None = None,
) -> str | None:
    """Return the measurement key a sensor contributes to, or None."""
    if device_class is None:
        return None
    key = DEVICE_CLASS_TO_MEASUREMENT.get(device_class)
    if key is None:
        return None
    if key == TEMPERATURE:
        haystack = " ".join(filter(None, (translation_key, entity_id, name)))
        for derived_key, pattern in _DERIVED_TEMPERATURE_HINTS:
            if pattern.search(haystack):
                key = derived_key
                break
    if to_canonical(key, 0.0, unit) is None:
        return None
    return key


def to_canonical(key: str, value: float, unit: str | None) -> float | None:
    """Convert ``value`` from ``unit`` to the canonical unit of ``key``.

    Returns None when the unit is unknown for that measurement.
    """
    mtype = MEASUREMENTS[key]
    unit = normalize_unit(unit)
    if unit is None:
        # Some integrations omit the unit for percentages / ppm.
        unit = mtype.unit
    conv = mtype.conversions.get(unit)
    if conv is None:
        return None
    scale, offset = conv
    return value * scale + offset
