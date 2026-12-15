"""Room Climate: per-room average of climate sensors with outlier exclusion."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr

from .const import (
    CLIMATE_INCLUDE,
    CLIMATE_SEPARATE,
    CONF_AREA,
    CONF_CLIMATE_MODE,
    CONF_INCLUDE_CLIMATE,
    DOMAIN,
)
from .coordinator import RoomClimateConfigEntry, RoomClimateCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: RoomClimateConfigEntry) -> bool:
    """Set up a room from a config entry."""
    coordinator = RoomClimateCoordinator(hass, entry)
    entry.runtime_data = coordinator

    area_id = entry.options.get(CONF_AREA)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    dev_reg = dr.async_get(hass)
    # Entity ids and names are prefixed with the area name: when the room is
    # named like its area, use a generic device name ("Climate") to avoid
    # "Living room Living room Average temperature".
    if area is not None and entry.title.casefold() == area.name.casefold():
        naming: dict = {"translation_key": "room", "name": None}
    else:
        naming = {"name": entry.title}
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        **naming,
        manufacturer="Room Climate",
        model="Room aggregate",
        entry_type=dr.DeviceEntryType.SERVICE,
    )
    if area is not None and device.area_id != area.id:
        dev_reg.async_update_device(device.id, area_id=area.id)

    await coordinator.async_start()
    entry.async_on_unload(coordinator.async_stop)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_platforms_ready()
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: RoomClimateConfigEntry) -> bool:
    """Migrate options from older versions."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        # 1.1 -> 1.2: boolean "include climate" becomes a three-way mode.
        options = dict(entry.options)
        if CONF_INCLUDE_CLIMATE in options:
            include = options.pop(CONF_INCLUDE_CLIMATE)
            options[CONF_CLIMATE_MODE] = CLIMATE_INCLUDE if include else CLIMATE_SEPARATE
        options.setdefault(CONF_CLIMATE_MODE, CLIMATE_SEPARATE)
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RoomClimateConfigEntry) -> bool:
    """Unload a room."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data.async_clear_issues()
    return unloaded
