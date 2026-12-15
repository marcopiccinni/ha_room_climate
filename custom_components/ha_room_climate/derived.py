"""Values derived from air temperature (°C) and relative humidity (%).

Pure module: no Home Assistant imports.
"""

from __future__ import annotations

import math

# Magnus-Tetens coefficients (Sonntag 1990), valid roughly -45..60 °C.
_A = 17.62
_B = 243.12
_E0 = 6.112  # hPa

MOLD_LOW = "low"
MOLD_MEDIUM = "medium"
MOLD_HIGH = "high"
MOLD_RISK_OPTIONS = [MOLD_LOW, MOLD_MEDIUM, MOLD_HIGH]


def _valid(temperature: float | None, humidity: float | None) -> bool:
    return (
        temperature is not None
        and humidity is not None
        and 0 < humidity <= 100
        and -60 < temperature < 70
    )


def vapour_pressure(temperature: float, humidity: float) -> float:
    """Actual water vapour pressure in hPa."""
    saturation = _E0 * math.exp(_A * temperature / (_B + temperature))
    return humidity / 100 * saturation


def dew_point(temperature: float | None, humidity: float | None) -> float | None:
    """Dew point in °C."""
    if not _valid(temperature, humidity):
        return None
    gamma = math.log(humidity / 100) + _A * temperature / (_B + temperature)
    return _B * gamma / (_A - gamma)


def absolute_humidity(temperature: float | None, humidity: float | None) -> float | None:
    """Absolute humidity in g/m³."""
    if not _valid(temperature, humidity):
        return None
    e_hpa = vapour_pressure(temperature, humidity)
    # rho = e / (Rv * T), Rv = 461.5 J/(kg K); e in Pa -> kg/m³ -> g/m³
    return e_hpa * 100 / (461.5 * (temperature + 273.15)) * 1000


def apparent_temperature(temperature: float | None, humidity: float | None) -> float | None:
    """Apparent (feels-like) temperature in °C, indoor (no wind, no sun).

    Australian Bureau of Meteorology formula (Steadman 1994) with wind = 0.
    """
    if not _valid(temperature, humidity):
        return None
    e_hpa = humidity / 100 * 6.105 * math.exp(17.27 * temperature / (237.7 + temperature))
    return temperature + 0.33 * e_hpa - 4.0


def mold_risk(temperature: float | None, humidity: float | None) -> str | None:
    """Rough indoor mould risk from the room air.

    Mould grows from ~70 % relative humidity at the surface; surfaces near
    windows and external walls are colder than the room air, so the air
    humidity thresholds are kept lower than that.
    """
    if not _valid(temperature, humidity):
        return None
    if humidity >= 70:
        return MOLD_HIGH
    if humidity >= 60:
        return MOLD_MEDIUM
    return MOLD_LOW


CALCULATORS = {
    "dew_point": dew_point,
    "absolute_humidity": absolute_humidity,
    "apparent_temperature": apparent_temperature,
}
