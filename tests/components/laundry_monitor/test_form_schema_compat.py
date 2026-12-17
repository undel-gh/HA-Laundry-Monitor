"""Characterize the real HA form schema compatibility boundary."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, get_args, get_type_hints

import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowHandler, FlowResultType
from homeassistant.helpers.data_entry_flow import FlowManagerIndexView

from custom_components.laundry_monitor import config_flow as laundry_flow
from custom_components.laundry_monitor.const import (
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_POWER_SENSOR,
    CONF_TRACK_LAUNDRY,
    DOMAIN,
)

from ._ha_compat import MockConfigEntry
from .test_options_flow import CUSTOM_OPTIONS


@pytest.mark.parametrize(
    "form",
    ["user", "reconfigure", "options", "options-current"],
)
async def test_real_form_preserves_schema_identity(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    form: str,
) -> None:
    """Pass the original builder object to the real form on every Core pin."""
    built: list[vol.Schema] = []
    config_builder = laundry_flow._config_schema
    options_builder = laundry_flow._options_schema

    def capture_config(defaults: Mapping[str, Any] | None = None) -> vol.Schema:
        schema = config_builder(defaults)
        built.append(schema)
        return schema

    def capture_options(
        defaults: Mapping[str, Any] | None = None,
        *,
        current_sensor_configured: bool = False,
    ) -> vol.Schema:
        schema = options_builder(
            defaults, current_sensor_configured=current_sensor_configured
        )
        built.append(schema)
        return schema

    monkeypatch.setattr(laundry_flow, "_config_schema", capture_config)
    monkeypatch.setattr(laundry_flow, "_options_schema", capture_options)

    data = {
        CONF_NAME: "Saved washer",
        CONF_POWER_SENSOR: "sensor.power",
        CONF_DOOR_SENSOR: "binary_sensor.door",
        CONF_TRACK_LAUNDRY: True,
    }
    if form == "options-current":
        data[CONF_CURRENT_SENSOR] = "sensor.current"
    if form == "user":
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        manager = hass.config_entries.flow
    else:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Saved washer",
            data=data,
            options=CUSTOM_OPTIONS,
        )
        entry.add_to_hass(hass)
        if form == "reconfigure":
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={
                    "source": config_entries.SOURCE_RECONFIGURE,
                    "entry_id": entry.entry_id,
                },
            )
            manager = hass.config_entries.flow
        else:
            result = await hass.config_entries.options.async_init(entry.entry_id)
            manager = hass.config_entries.options

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}
    assert len(built) == 1
    schema = result["data_schema"]
    assert schema is built[0]
    assert type(schema) is vol.Schema
    schema_hint = get_type_hints(FlowHandler.async_show_form)["data_schema"]
    assert type(schema) in get_args(schema_hint)

    # Real HA serialization, including the original ordered marker keys.
    fields = FlowManagerIndexView(manager)._prepare_result_json(result)["data_schema"]
    assert [field["name"] for field in fields] == [
        marker.schema for marker in schema.schema
    ]
    if form.startswith("options"):
        assert len(fields) == (25 if form == "options-current" else 23)
    else:
        assert len(fields) == 9
