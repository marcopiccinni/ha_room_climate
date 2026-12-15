"""Config and options flow for Room Climate."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar, selector
import voluptuous as vol

from .const import (
    CLIMATE_MODES,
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
    DERIVED_POLICIES,
    DOMAIN,
)
from .measurements import MEASUREMENTS

CONF_ENTITY = "entity_id"

_SOURCE_DOMAINS = ["sensor", "climate"]


def _sources_schema(options: dict[str, Any]) -> dict[Any, Any]:
    return {
        vol.Optional(
            CONF_AREA, description={"suggested_value": options.get(CONF_AREA)}
        ): selector.AreaSelector(),
        vol.Optional(CONF_INCLUDE, default=options.get(CONF_INCLUDE, [])): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=_SOURCE_DOMAINS, multiple=True)
        ),
        vol.Optional(CONF_EXCLUDE, default=options.get(CONF_EXCLUDE, [])): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=_SOURCE_DOMAINS, multiple=True)
        ),
        vol.Optional(
            CONF_CLIMATE_MODE,
            default=options.get(CONF_CLIMATE_MODE, DEFAULT_OPTIONS[CONF_CLIMATE_MODE]),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=CLIMATE_MODES,
                translation_key=CONF_CLIMATE_MODE,
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
    }


def _number(minimum: float, maximum: float, step: float, unit: str | None = None):
    config = selector.NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def _clean_sources(user_input: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(user_input)
    cleaned[CONF_AREA] = user_input.get(CONF_AREA) or None
    return cleaned


class RoomClimateConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create one entry per room."""

    VERSION = 1
    MINOR_VERSION = 2

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            options = _clean_sources(user_input)
            name = options.pop(CONF_NAME, "").strip()
            if not options[CONF_AREA] and not options.get(CONF_INCLUDE):
                errors["base"] = "no_sources"
            else:
                if options[CONF_AREA]:
                    await self.async_set_unique_id(options[CONF_AREA])
                    self._abort_if_unique_id_configured()
                    if not name:
                        area = ar.async_get(self.hass).async_get_area(options[CONF_AREA])
                        name = area.name if area else options[CONF_AREA]
                if not name:
                    errors[CONF_NAME] = "name_required"
                else:
                    return self.async_create_entry(
                        title=name, data={}, options={**DEFAULT_OPTIONS, **options}
                    )

        schema = vol.Schema(
            {
                vol.Optional(CONF_NAME): selector.TextSelector(),
                **_sources_schema(user_input or {}),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> RoomClimateOptionsFlow:
        return RoomClimateOptionsFlow()


class RoomClimateOptionsFlow(OptionsFlowWithReload):
    """Menu-based options."""

    def __init__(self) -> None:
        self._calibration_entity: str | None = None

    @property
    def _options(self) -> dict[str, Any]:
        return {**DEFAULT_OPTIONS, **self.config_entry.options}

    def _save(self, changes: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self._options, **changes})

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=["sources", "outliers", "thresholds", "calibration", "derived"],
        )

    async def async_step_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cleaned = _clean_sources(user_input)
            if not cleaned[CONF_AREA] and not cleaned.get(CONF_INCLUDE):
                errors["base"] = "no_sources"
            else:
                return self._save(cleaned)
        return self.async_show_form(
            step_id="sources",
            data_schema=vol.Schema(_sources_schema(user_input or self._options)),
            errors=errors,
        )

    async def async_step_outliers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_MIN_SENSORS] = int(user_input[CONF_MIN_SENSORS])
            return self._save(user_input)
        opts = self._options
        schema = vol.Schema(
            {
                vol.Required(CONF_OUTLIER_K, default=opts[CONF_OUTLIER_K]): _number(1, 10, 0.1),
                vol.Required(CONF_MIN_SENSORS, default=opts[CONF_MIN_SENSORS]): _number(3, 10, 1),
                vol.Required(CONF_PERSISTENCE, default=opts[CONF_PERSISTENCE]): _number(
                    0, 240, 1, "min"
                ),
                vol.Required(CONF_REPAIR_AFTER, default=opts[CONF_REPAIR_AFTER]): _number(
                    0, 1440, 1, "min"
                ),
                vol.Required(CONF_STALE, default=opts[CONF_STALE]): _number(0, 1440, 5, "min"),
            }
        )
        return self.async_show_form(step_id="outliers", data_schema=schema)

    async def async_step_thresholds(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        keys = [k for k, m in MEASUREMENTS.items() if m.outlier_detection]
        if user_input is not None:
            thresholds = {
                key: float(user_input[key])
                for key in keys
                if key in user_input and float(user_input[key]) != MEASUREMENTS[key].abs_threshold
            }
            return self._save({CONF_THRESHOLDS: thresholds})
        current: dict[str, float] = self._options[CONF_THRESHOLDS]
        schema = vol.Schema(
            {
                vol.Required(
                    key, default=current.get(key, MEASUREMENTS[key].abs_threshold)
                ): _number(0, 5000, 0.1, MEASUREMENTS[key].unit)
                for key in keys
            }
        )
        return self.async_show_form(step_id="thresholds", data_schema=schema)

    async def async_step_calibration(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        coordinator = getattr(self.config_entry, "runtime_data", None)
        sources = sorted({s.entity_id for s in coordinator.sources}) if coordinator else []
        if not sources:
            return self.async_abort(reason="no_sources_found")
        if user_input is not None:
            self._calibration_entity = user_input[CONF_ENTITY]
            return await self.async_step_calibration_entity()
        schema = vol.Schema(
            {
                vol.Required(CONF_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(include_entities=sources)
                )
            }
        )
        return self.async_show_form(step_id="calibration", data_schema=schema)

    async def async_step_calibration_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entity_id = self._calibration_entity
        assert entity_id is not None
        calibration: dict[str, dict[str, float]] = dict(self._options[CONF_CALIBRATION])
        if user_input is not None:
            offset = float(user_input[CONF_OFFSET])
            weight = float(user_input[CONF_WEIGHT])
            if offset == 0 and weight == 1:
                calibration.pop(entity_id, None)
            else:
                calibration[entity_id] = {CONF_OFFSET: offset, CONF_WEIGHT: weight}
            return self._save({CONF_CALIBRATION: calibration})
        current = calibration.get(entity_id, {})
        schema = vol.Schema(
            {
                vol.Required(CONF_OFFSET, default=current.get(CONF_OFFSET, 0.0)): _number(
                    -1000, 1000, 0.1
                ),
                vol.Required(CONF_WEIGHT, default=current.get(CONF_WEIGHT, 1.0)): _number(
                    0, 10, 0.1
                ),
            }
        )
        return self.async_show_form(
            step_id="calibration_entity",
            data_schema=schema,
            description_placeholders={"entity_id": entity_id},
        )

    async def async_step_derived(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        opts = self._options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DERIVED_POLICY, default=opts[CONF_DERIVED_POLICY]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=DERIVED_POLICIES,
                        translation_key=CONF_DERIVED_POLICY,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(CONF_COMPUTED_WEIGHT, default=opts[CONF_COMPUTED_WEIGHT]): _number(
                    0, 10, 0.1
                ),
                vol.Required(
                    CONF_SET_AREA_SENSORS, default=opts[CONF_SET_AREA_SENSORS]
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="derived", data_schema=schema)
