"""End-to-end tests of a configured room."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.ha_room_climate.const import (
    CONF_AREA,
    CONF_CALIBRATION,
    CONF_EXCLUDE,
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
