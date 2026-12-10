"""Test the Laundry Monitor config flow."""

from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.laundry_monitor.config_flow import _config_schema
from custom_components.laundry_monitor.const import (
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_ELECTRICAL_SPIN_POWER_THRESHOLD,
    CONF_HYBRID_SPIN_ENABLED,
    CONF_POWER_SENSOR,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
)

from ._ha_compat import MockConfigEntry


async def test_user_flow(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test creating an entry with all recommended sources."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}

    user_input = {
        CONF_NAME: "Washing Machine",
        CONF_POWER_SENSOR: "sensor.washing_machine_power",
        CONF_CURRENT_SENSOR: "sensor.washing_machine_current",
        CONF_DOOR_SENSOR: "binary_sensor.washing_machine_door",
        CONF_VIBRATION_SENSOR: "binary_sensor.washing_machine_vibration",
        CONF_TRACK_LAUNDRY: True,
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Washing Machine"
    assert result["data"] == user_input


async def test_power_only_configuration_is_allowed(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test basic operation needs only the power sensor."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )

    user_input = {
        CONF_NAME: "Washing Machine",
        CONF_POWER_SENSOR: "sensor.washing_machine_power",
        CONF_TRACK_LAUNDRY: False,
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == user_input


async def test_duplicate_power_sensor_is_rejected(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test the same required power sensor cannot be reused."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        title="Existing washing machine",
        data={
            CONF_NAME: "Existing washing machine",
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_TRACK_LAUNDRY: False,
        },
    )
    existing.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={
            CONF_NAME: "Second washing machine",
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_TRACK_LAUNDRY: False,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "already_configured"}


async def test_only_power_sensor_is_required_in_schema(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test only the power selector is required."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )

    markers = {marker.schema: marker for marker in result["data_schema"].schema}

    assert isinstance(markers[CONF_POWER_SENSOR], vol.Required)
    assert isinstance(markers[CONF_CURRENT_SENSOR], vol.Optional)
    assert isinstance(markers[CONF_DOOR_SENSOR], vol.Optional)
    assert isinstance(markers[CONF_VIBRATION_SENSOR], vol.Optional)


async def test_reconfigure_cannot_remove_vibration_when_hybrid_enabled(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test reconfigure preserves the vibration source required by hybrid."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Washing Machine",
        data={
            CONF_NAME: "Washing Machine",
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_VIBRATION_SENSOR: "binary_sensor.washing_machine_vibration",
            CONF_TRACK_LAUNDRY: False,
        },
        options={
            CONF_HYBRID_SPIN_ENABLED: True,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
        },
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Washing Machine",
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_TRACK_LAUNDRY: False,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {
        CONF_VIBRATION_SENSOR: "hybrid_spin_requires_vibration_sensor"
    }
    assert entry.data[CONF_VIBRATION_SENSOR] == (
        "binary_sensor.washing_machine_vibration"
    )


def test_name_selector_serialization() -> None:
    """Preserve the plain text selector, defaults, and string validation."""
    schema = _config_schema({CONF_NAME: "Saved washer"})
    marker, selector = next(iter(schema.schema.items()))
    assert marker.schema == CONF_NAME
    assert isinstance(marker, vol.Required)
    assert marker.default() == "Saved washer"
    config = selector.serialize()["selector"]["text"]
    assert config["type"] == "text"
    assert type(config["type"]) is str
    assert config["multiline"] is False
    assert config["multiple"] is False
    assert selector("New washer") == "New washer"
    assert schema({CONF_POWER_SENSOR: "sensor.power"})[CONF_NAME] == "Saved washer"
