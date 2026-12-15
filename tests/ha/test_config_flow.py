"""Config and options flow tests."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_room_climate.const import (
    CONF_AREA,
    CONF_CALIBRATION,
    CONF_INCLUDE,
    CONF_OUTLIER_K,
    CONF_THRESHOLDS,
    DEFAULT_OPTIONS,
    DOMAIN,
)

from .conftest import add_sensor


async def test_user_flow_area(hass: HomeAssistant, area) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_AREA: area.id})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Soggiorno"
    assert result["options"][CONF_AREA] == area.id
    assert result["result"].unique_id == area.id

    # Same area twice is refused.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_AREA: area.id})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_flow_errors(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "no_sources"}

    t1 = add_sensor(hass, None, "t1", "20.0")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_INCLUDE: [t1]})
    assert result["errors"] == {"name": "name_required"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Studio", CONF_INCLUDE: [t1]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Studio"


async def test_options_flow(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    entry = MockConfigEntry(
        domain=DOMAIN, title="Soggiorno", data={}, options={**DEFAULT_OPTIONS, CONF_AREA: area.id}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "outliers"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_OUTLIER_K: 4.0,
            "min_sensors": 3,
            "persistence_minutes": 5,
            "repair_after_minutes": 20,
            "stale_minutes": 60,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_OUTLIER_K] == 4.0
    assert entry.options[CONF_AREA] == area.id
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "thresholds"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**{k: v for k, v in _defaults(result).items()}, "temperature": 2.0}
    )
    assert entry.options[CONF_THRESHOLDS] == {"temperature": 2.0}
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "calibration"}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity_id": t1})
    assert result["step_id"] == "calibration_entity"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"offset": -0.5, "weight": 2.0}
    )
    assert entry.options[CONF_CALIBRATION] == {t1: {"offset": -0.5, "weight": 2.0}}
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "derived"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"derived_policy": "measured", "computed_weight": 1.0, "set_area_sensors": True},
    )
    assert entry.options["derived_policy"] == "measured"


def _defaults(result) -> dict:
    return {
        str(key): key.default()
        for key in result["data_schema"].schema
        if callable(getattr(key, "default", None))
    }
