"""End-to-end tests of a configured room."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.ha_room_climate.const import (
    CLIMATE_EXCLUDE,
    CLIMATE_INCLUDE,
    CLIMATE_SEPARATE,
    CONF_AREA,
    CONF_CALIBRATION,
    CONF_CLIMATE_MODE,
    CONF_EXCLUDE,
    CONF_INCLUDE,
    CONF_SET_AREA_SENSORS,
    DEFAULT_OPTIONS,
    DOMAIN,
    EVENT_OUTLIER,
)

from .conftest import add_sensor


async def setup_room(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Soggiorno",
        data={},
        options={**DEFAULT_OPTIONS, **options},
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def entity(hass: HomeAssistant, entry: MockConfigEntry, key: str, domain: str = "sensor") -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
    assert entity_id, key
    return entity_id


async def test_averages_and_derived(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "t2", "68.0", unit="°F")
    add_sensor(hass, area.id, "h1", "50", "humidity", "%")
    add_sensor(hass, area.id, "co2", "600", "carbon_dioxide", "ppm")
    add_sensor(hass, area.id, "dew", "9.5", translation_key="dew_point")
    # Diagnostic sensors and other areas are ignored.
    add_sensor(hass, area.id, "chip", "45.0", entity_category=EntityCategory.DIAGNOSTIC)
    add_sensor(hass, None, "elsewhere", "30.0")

    entry = await setup_room(hass, **{CONF_AREA: area.id})

    temp = hass.states.get(entity(hass, entry, "temperature"))
    assert float(temp.state) == 20.0
    assert sorted(temp.attributes["sources"]) == ["sensor.t1", "sensor.t2"]
    assert hass.states.get(entity(hass, entry, "humidity")).state == "50.0"
    assert hass.states.get(entity(hass, entry, "co2")).state == "600.0"

    dew = hass.states.get(entity(hass, entry, "dew_point"))
    # Combined: computed 9.26 and measured 9.5 -> mean.
    assert abs(float(dew.state) - (9.26 + 9.5) / 2) < 0.01
    assert dew.attributes["computed"] == 9.26
    assert dew.attributes["computed_vs_measured_delta"] == 0.24

    assert hass.states.get(entity(hass, entry, "absolute_humidity")) is not None
    assert hass.states.get(entity(hass, entry, "mold_risk")).state == "low"
    assert hass.states.get(entity(hass, entry, "anomaly", "binary_sensor")).state == "off"


async def test_live_update_and_new_sensor(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    temp_id = entity(hass, entry, "temperature")

    hass.states.async_set(t1, "22.0", {"device_class": "temperature", "unit_of_measurement": "°C"})
    await hass.async_block_till_done()
    assert hass.states.get(temp_id).state == "22.0"

    # A new sensor assigned to the area is picked up automatically.
    add_sensor(hass, area.id, "t2", "24.0")
    add_sensor(hass, area.id, "h1", "55", "humidity", "%")
    await hass.async_block_till_done()
    # Registry changes are debounced.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert hass.states.get(temp_id).state == "23.0"
    assert hass.states.get(entity(hass, entry, "humidity")).state == "55.0"


async def test_outlier_flow(hass: HomeAssistant, area, freezer: FrozenDateTimeFactory) -> None:
    ids = [add_sensor(hass, area.id, f"t{i}", v) for i, v in enumerate(("21.0", "21.2", "21.1"))]
    events = async_capture_events(hass, EVENT_OUTLIER)
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    temp_id = entity(hass, entry, "temperature")
    problem_id = entity(hass, entry, "anomaly", "binary_sensor")

    attrs = {"device_class": "temperature", "unit_of_measurement": "°C"}
    hass.states.async_set(ids[2], "26.0", attrs)
    await hass.async_block_till_done()
    assert hass.states.get(problem_id).state == "off"  # persistence not elapsed

    for _ in range(11):
        freezer.tick(timedelta(minutes=1))
        hass.states.async_set(ids[2], "26.0", attrs, force_update=True)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert hass.states.get(problem_id).state == "on"
    assert float(hass.states.get(temp_id).state) == 21.1
    detected = [e for e in events if e.data["kind"] == "detected"]
    assert len(detected) == 1
    assert detected[0].data["entity_id"] == ids[2]
    assert detected[0].data["room"] == "Soggiorno"

    issues = ir.async_get(hass)
    assert not [i for (d, i) in issues.issues if d == DOMAIN]

    for _ in range(31):
        freezer.tick(timedelta(minutes=1))
        hass.states.async_set(ids[2], "26.0", attrs, force_update=True)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    room_issues = [i for (d, i) in issues.issues if d == DOMAIN]
    assert len(room_issues) == 1
    issue = issues.async_get_issue(DOMAIN, room_issues[0])
    assert issue.translation_key == "outlier"
    assert issue.translation_placeholders["entity_id"] == ids[2]

    # Back in range: cleared everywhere.
    hass.states.async_set(ids[2], "21.2", attrs)
    await hass.async_block_till_done()
    assert hass.states.get(problem_id).state == "off"
    assert [e.data["kind"] for e in events][-1] == "cleared"
    assert not [i for (d, i) in issues.issues if d == DOMAIN]


async def test_exclude_and_calibration(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    t2 = add_sensor(hass, area.id, "t2", "22.0")
    t3 = add_sensor(hass, area.id, "t3", "40.0")
    entry = await setup_room(
        hass,
        **{
            CONF_AREA: area.id,
            CONF_EXCLUDE: [t3],
            CONF_CALIBRATION: {t1: {"offset": 1.0, "weight": 3.0}, t2: {"offset": 0, "weight": 1}},
        },
    )
    # (21 * 3 + 22) / 4
    assert hass.states.get(entity(hass, entry, "temperature")).state == "21.25"


async def test_unavailable_sources(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    temp_id = entity(hass, entry, "temperature")
    hass.states.async_set(t1, "unavailable", {"device_class": "temperature"})
    await hass.async_block_till_done()
    assert hass.states.get(temp_id).state == "unavailable"


async def test_set_area_sensors(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "h1", "50", "humidity", "%")
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_SET_AREA_SENSORS: True})
    updated = ar.async_get(hass).async_get_area(area.id)
    assert updated.temperature_entity_id == entity(hass, entry, "temperature")
    assert updated.humidity_entity_id == entity(hass, entry, "humidity")


async def test_unload(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


def add_climate(hass: HomeAssistant, area_id: str, object_id: str, **attrs) -> str:
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "climate", "test", object_id, suggested_object_id=object_id
    )
    registry.async_update_entity(entry.entity_id, area_id=area_id)
    hass.states.async_set(entry.entity_id, attrs.pop("state", "heat"), attrs)
    return entry.entity_id


async def test_active_sources_by_device(hass: HomeAssistant, area) -> None:
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "aqara")}, name="Aqara studio"
    )
    t1 = add_sensor(hass, None, "aqara_t", "20.0", device_id=device.id)
    h1 = add_sensor(hass, None, "aqara_h", "50", "humidity", "%", device_id=device.id)
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    add_sensor(hass, area.id, "loose_t", "22.0")
    add_sensor(hass, area.id, "dead_h", "unavailable", "humidity", "%")

    entry = await setup_room(hass, **{CONF_AREA: area.id})
    state = hass.states.get(entity(hass, entry, "active_sources"))
    assert state.state == "2"  # Aqara (temperature + humidity) + loose sensor
    assert state.attributes["entities_used"] == 3
    assert state.attributes["entities_total"] == 4
    temps = {e["entity_id"]: e for e in state.attributes["by_measurement"]["temperature"]}
    assert temps[t1]["device"] == "Aqara studio"
    assert temps[t1]["status"] == "used"
    assert temps[t1]["value"] == 20.0
    hums = {e["entity_id"]: e for e in state.attributes["by_measurement"]["humidity"]}
    assert hums[h1]["status"] == "used"
    assert hums["sensor.dead_h"] == {
        "entity_id": "sensor.dead_h",
        "name": "dead h",
        "device": None,
        "status": "invalid",
        "reason": "unavailable",
    }


async def test_thermostat_separate(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "t2", "21.0")
    climate = add_climate(
        hass,
        area.id,
        "termostato",
        current_temperature=23.0,
        temperature=21.5,
        hvac_action="heating",
        friendly_name="Termostato",
    )
    entry = await setup_room(hass, **{CONF_AREA: area.id})  # default mode: separate
    temp = hass.states.get(entity(hass, entry, "temperature"))
    assert temp.state == "20.5"
    assert climate not in str(temp.attributes["sources"])
    assert temp.attributes["thermostats"][0]["offset"] == 2.5

    setpoint = hass.states.get(entity(hass, entry, "thermostat_setpoint_termostato"))
    assert setpoint.state == "21.5"
    assert setpoint.name.endswith("Termostato setpoint")
    offset = hass.states.get(entity(hass, entry, "thermostat_offset_termostato"))
    assert offset.state == "2.5"
    assert offset.attributes["device_class"] == "temperature_delta"
    assert offset.attributes["hvac_action"] == "heating"
    assert offset.attributes["in_average"] is False
    gap = hass.states.get(entity(hass, entry, "thermostat_setpoint_gap_termostato"))
    assert gap.state == "1.0"

    # Live: setpoint changed on the thermostat.
    hass.states.async_set(climate, "heat", {"current_temperature": 23.0, "temperature": 22.0})
    await hass.async_block_till_done()
    assert hass.states.get(gap.entity_id).state == "1.5"


async def test_thermostat_in_average_compares_with_others(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "t2", "21.0")
    add_climate(hass, area.id, "termostato", current_temperature=23.0, temperature=21.5)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: CLIMATE_INCLUDE})
    temp = hass.states.get(entity(hass, entry, "temperature"))
    assert float(temp.state) == round((20 + 21 + 23) / 3, 2)
    # Offset ignores the thermostat's own reading.
    assert hass.states.get(entity(hass, entry, "thermostat_offset_termostato")).state == "2.5"


async def test_thermostat_excluded(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_climate(hass, area.id, "termostato", current_temperature=23.0, temperature=21.5)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: CLIMATE_EXCLUDE})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"
    assert (
        er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_thermostat_setpoint_termostato"
        )
        is None
    )


async def test_thermostat_heat_cool_setpoint(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "21.0")
    add_climate(
        hass,
        area.id,
        "clima",
        state="heat_cool",
        current_temperature=21.0,
        target_temp_low=20.0,
        target_temp_high=24.0,
    )
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    setpoint = hass.states.get(entity(hass, entry, "thermostat_setpoint_clima"))
    assert setpoint.state == "22.0"
    assert setpoint.attributes["setpoint_low"] == 20.0
    assert setpoint.attributes["setpoint_high"] == 24.0


async def test_migrate_include_climate(hass: HomeAssistant, area) -> None:
    options = {**DEFAULT_OPTIONS, CONF_AREA: area.id, "include_climate": True}
    options.pop(CONF_CLIMATE_MODE)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Soggiorno", data={}, options=options, version=1, minor_version=1
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 2
    assert entry.options[CONF_CLIMATE_MODE] == CLIMATE_INCLUDE
    assert "include_climate" not in entry.options


async def test_migrate_keeps_existing_mode(hass: HomeAssistant, area) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Soggiorno",
        data={},
        options={**DEFAULT_OPTIONS, CONF_AREA: area.id, CONF_CLIMATE_MODE: CLIMATE_EXCLUDE},
        version=1,
        minor_version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options[CONF_CLIMATE_MODE] == CLIMATE_EXCLUDE


async def test_diagnostics(hass: HomeAssistant, area) -> None:
    from custom_components.ha_room_climate.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    add_sensor(hass, area.id, "t1", "20.0")
    add_climate(hass, area.id, "termostato", current_temperature=22.0, temperature=21.0)
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["thermostats"]["climate.termostato"]["offset"] == 2.0
    assert diag["details"]["temperature"][0]["entity_id"] == "sensor.t1"


def add_thermostat_device(hass: HomeAssistant, area_id: str, **attrs) -> tuple[str, str, str]:
    """Thermostat exposing a climate plus its own temperature/humidity sensors."""
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "trv")}, name="Termostato"
    )
    dev_reg.async_update_device(device.id, area_id=area_id)
    temp = add_sensor(hass, None, "trv_t", "26.0", device_id=device.id)
    hum = add_sensor(hass, None, "trv_h", "30", "humidity", "%", device_id=device.id)
    climate = add_climate(
        hass, area_id, "trv", **{"current_temperature": 26.0, "temperature": 21.0, **attrs}
    )
    er.async_get(hass).async_update_entity(climate, device_id=device.id)
    return climate, temp, hum


@pytest.mark.parametrize("mode", [CLIMATE_SEPARATE, CLIMATE_EXCLUDE])
async def test_thermostat_own_sensors_not_averaged(
    hass: HomeAssistant, area, freezer: FrozenDateTimeFactory, mode: str
) -> None:
    """Sensors of the thermostat device follow the thermostat mode."""
    ids = [add_sensor(hass, area.id, f"t{i}", v) for i, v in enumerate(("21.0", "21.2", "21.1"))]
    add_sensor(hass, area.id, "h1", "50", "humidity", "%")
    climate, trv_t, trv_h = add_thermostat_device(hass, area.id)
    events = async_capture_events(hass, EVENT_OUTLIER)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: mode})

    for _ in range(45):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    temp = hass.states.get(entity(hass, entry, "temperature"))
    assert float(temp.state) == 21.1
    assert sorted(temp.attributes["sources"]) == ids
    assert hass.states.get(entity(hass, entry, "humidity")).state == "50.0"
    # Never reported as temporarily excluded.
    assert not events
    assert hass.states.get(entity(hass, entry, "anomaly", "binary_sensor")).state == "off"
    assert not [i for (d, i) in ir.async_get(hass).issues if d == DOMAIN]

    details = hass.states.get(entity(hass, entry, "active_sources")).attributes["by_measurement"]
    not_used = {
        e["entity_id"]: e["reason"]
        for rows in details.values()
        for e in rows
        if e["status"] == "not_used"
    }
    assert not_used == {climate: "thermostat", trv_t: "thermostat", trv_h: "thermostat"}


async def test_thermostat_own_sensor_added_by_hand_is_used(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    _, trv_t, _ = add_thermostat_device(hass, area.id)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_INCLUDE: [trv_t]})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "23.0"
    # The room the thermostat is compared with does not include its own sensor.
    assert hass.states.get(entity(hass, entry, "thermostat_offset_trv")).state == "6.0"


async def test_thermostat_in_average_counted_once(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    _, _, trv_h = add_thermostat_device(hass, area.id)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: CLIMATE_INCLUDE})
    temp = hass.states.get(entity(hass, entry, "temperature"))
    assert temp.state == "23.0"
    assert temp.attributes["used"] == ["sensor.t1", "climate.trv#current_temperature"]
    # The climate has no humidity: the sensor of the device provides it.
    assert hass.states.get(entity(hass, entry, "humidity")).attributes["used"] == [trv_h]
    assert hass.states.get(entity(hass, entry, "thermostat_offset_trv")).state == "6.0"


async def test_used_sources_by_measurement(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "t2", "unavailable")
    add_sensor(hass, area.id, "h1", "50", "humidity", "%")
    _, trv_t, _ = add_thermostat_device(hass, area.id)
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    state = hass.states.get(entity(hass, entry, "used_sources_temperature"))
    assert state.state == "t1"
    assert state.attributes["count"] == 1
    assert [e["entity_id"] for e in state.attributes["used"]] == ["sensor.t1"]
    assert {e["entity_id"]: e["reason"] for e in state.attributes["not_used"]} == {
        "sensor.t2": "unavailable",
        trv_t: "thermostat",
        "climate.trv": "thermostat",
    }
    assert hass.states.get(entity(hass, entry, "used_sources_humidity")).state == "h1"

    by_device = hass.states.get(entity(hass, entry, "active_sources")).attributes["by_device"]
    assert by_device == [
        {"device": "h1", "measurements": ["humidity"], "entities": ["sensor.h1"]},
        {"device": "t1", "measurements": ["temperature"], "entities": ["sensor.t1"]},
    ]


async def test_used_sources_state_fits_the_limit(hass: HomeAssistant, area) -> None:
    for i in range(30):
        add_sensor(hass, area.id, f"sensore_con_nome_lungo_{i:02}", "20.0")
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    state = hass.states.get(entity(hass, entry, "used_sources_temperature"))
    assert len(state.state) <= 255
    shown, _, more = state.state.rpartition(", +")
    assert len(shown.split(", ")) + int(more) == 30
    assert state.attributes["count"] == 30


async def test_compared_only_sources_are_not_listed_as_used(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    t2 = add_sensor(hass, area.id, "t2", "21.0")
    entry = await setup_room(
        hass, **{CONF_AREA: area.id, CONF_CALIBRATION: {t2: {"offset": 0, "weight": 0}}}
    )
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"
    state = hass.states.get(entity(hass, entry, "used_sources_temperature"))
    assert [e["entity_id"] for e in state.attributes["used"]] == [t1]
    assert state.attributes["not_used"][0]["status"] == "compared"
    assert hass.states.get(entity(hass, entry, "active_sources")).state == "1"


async def test_all_weights_zero_are_used(hass: HomeAssistant, area) -> None:
    t1 = add_sensor(hass, area.id, "t1", "20.0")
    entry = await setup_room(
        hass, **{CONF_AREA: area.id, CONF_CALIBRATION: {t1: {"offset": 0, "weight": 0}}}
    )
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"
    assert hass.states.get(entity(hass, entry, "used_sources_temperature")).state == "t1"


def add_named_device(hass: HomeAssistant, area_id: str, name: str, model: str | None = None) -> str:
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", name)}, name=name, model=model
    )
    dev_reg.async_update_device(device.id, area_id=area_id)
    return device.id


@pytest.mark.parametrize(
    ("name", "model"),
    [("Termostato Sala", None), ("Living Thermostat", None), ("Sala", "Smart TRV 2")],
)
@pytest.mark.parametrize("mode", [CLIMATE_SEPARATE, CLIMATE_EXCLUDE])
async def test_thermostat_device_without_climate(
    hass: HomeAssistant, area, mode: str, name: str, model: str | None
) -> None:
    """The climate entity is on another device: the thermostat is told by its name."""
    add_sensor(hass, area.id, "t1", "20.0")
    add_climate(hass, area.id, "sala", current_temperature=26.0, temperature=21.0)
    device_id = add_named_device(hass, area.id, name, model)
    trv = add_sensor(hass, None, "sala_t", "26.0", device_id=device_id)
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: mode})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"
    state = hass.states.get(entity(hass, entry, "used_sources_temperature"))
    assert state.state == "t1"
    assert {e["entity_id"]: e["reason"] for e in state.attributes["not_used"]}[trv] == "thermostat"


async def test_thermostat_sensor_without_device(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    add_sensor(hass, area.id, "termostato_sala_temperatura", "26.0")
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"


async def test_thermostat_with_disabled_climate(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    climate, _, _ = add_thermostat_device(hass, area.id)
    ent_reg = er.async_get(hass)
    device_id = ent_reg.async_get(climate).device_id
    dr.async_get(hass).async_update_device(device_id, name_by_user="Sala")
    ent_reg.async_update_entity(climate, disabled_by=er.RegistryEntryDisabler.USER)
    entry = await setup_room(hass, **{CONF_AREA: area.id})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "20.0"


async def test_named_thermostat_used_when_asked(hass: HomeAssistant, area) -> None:
    add_sensor(hass, area.id, "t1", "20.0")
    device_id = add_named_device(hass, area.id, "Termostato Sala")
    trv = add_sensor(hass, None, "sala_t", "26.0", device_id=device_id)
    # In the average.
    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: CLIMATE_INCLUDE})
    assert hass.states.get(entity(hass, entry, "temperature")).state == "23.0"
    # Added by hand: used in every mode, and marked in the list.
    hass.config_entries.async_update_entry(
        entry, options={**DEFAULT_OPTIONS, CONF_AREA: area.id, CONF_INCLUDE: [trv]}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity(hass, entry, "temperature")).state == "23.0"
    used = hass.states.get(entity(hass, entry, "used_sources_temperature")).attributes["used"]
    assert {e["entity_id"]: e.get("manual", False) for e in used} == {"sensor.t1": False, trv: True}


@pytest.mark.parametrize(
    ("mode", "average", "devices"),
    [
        (CLIMATE_SEPARATE, "19.16", ["RM4 mini", "SONOFF SNZB-02B 5"]),
        (CLIMATE_EXCLUDE, "19.16", ["RM4 mini", "SONOFF SNZB-02B 5"]),
        # The thermostat counts once: (20 + 19.32 + 19) / 3.
        (CLIMATE_INCLUDE, "19.44", ["RM4 mini", "SONOFF SNZB-02B 5", "Termostato Sala"]),
    ],
)
async def test_thermostat_split_in_two_devices(
    hass: HomeAssistant, area, mode: str, average: str, devices: list[str]
) -> None:
    """Climate and sensor of one thermostat on two devices with the same name."""
    dev_reg = dr.async_get(hass)
    ids = {}
    for key, name in (
        ("climate", "Termostato Sala"),
        ("sensor", "Termostato Sala"),
        ("rm4", "RM4 mini"),
        ("sonoff", "SONOFF SNZB-02B 5"),
    ):
        owner = MockConfigEntry(domain="test")
        owner.add_to_hass(hass)
        ids[key] = dev_reg.async_get_or_create(
            config_entry_id=owner.entry_id, identifiers={("test", key)}, name=name
        ).id
        dev_reg.async_update_device(ids[key], area_id=area.id)
    climate = add_climate(hass, area.id, "sala", current_temperature=20.0, temperature=18.0)
    er.async_get(hass).async_update_entity(climate, device_id=ids["climate"])
    add_sensor(
        hass, None, "termostato_sala_temperatura_attuale", "20.0", device_id=ids["sensor"]
    )
    add_sensor(hass, None, "rm4_t", "19.32", device_id=ids["rm4"])
    add_sensor(hass, None, "sonoff_t", "19.0", device_id=ids["sonoff"])

    entry = await setup_room(hass, **{CONF_AREA: area.id, CONF_CLIMATE_MODE: mode})
    assert hass.states.get(entity(hass, entry, "temperature")).state == average
    state = hass.states.get(entity(hass, entry, "used_sources_temperature"))
    assert state.state == ", ".join(devices)
    assert hass.states.get(entity(hass, entry, "active_sources")).state == str(len(devices))
    if mode != CLIMATE_EXCLUDE:
        # Compared with the other two sensors only.
        offset = hass.states.get(entity(hass, entry, "thermostat_offset_sala"))
        assert offset.state == "0.84"
