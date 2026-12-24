"""Diagnostics download."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import RoomClimateConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RoomClimateConfigEntry
) -> dict[str, Any]:
    """Return the room state."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "title": entry.title,
        "options": dict(entry.options),
        "sources": [asdict(s) for s in coordinator.sources],
        "not_used": [asdict(s) for s in coordinator.not_used],
        "values": data.values if data else None,
        "computed": data.computed if data else None,
        "computed_delta": data.computed_delta if data else None,
        "invalid": data.invalid if data else None,
        "thermostats": (
            {
                eid: {**asdict(t), "offset": t.offset, "setpoint_gap": t.setpoint_gap}
                for eid, t in data.thermostats.items()
            }
            if data
            else None
        ),
        "devices_used": data.devices_used if data else None,
        "details": data.details if data else None,
        "results": {
            key: {
                "value": r.value,
                "median": r.median,
                "threshold": r.threshold,
                "disagreement": r.disagreement,
                "sources": [asdict(s) for s in r.sources],
            }
            for key, r in (data.results.items() if data else ())
        },
    }
