"""End-to-end characterization of config and options flow acceptance."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.laundry_monitor.const import (
    CONF_ACTIVITY_THRESHOLD,
    CONF_CURRENT_ACTIVITY_THRESHOLD,
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_POWER_SENSOR,
    CONF_START_THRESHOLD,
    CONF_TRACK_LAUNDRY,
    DOMAIN,
)

from ._ha_compat import MockConfigEntry
from .test_options_flow import CUSTOM_OPTIONS


@pytest.mark.parametrize("scenario", ["unchanged", "changed", "duplicate-retry"])
async def test_reconfigure_update_reload_contract(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    scenario: str,
) -> None:
    """Preserve own-source acceptance, duplicate rejection and real reloads."""
    original = {
        CONF_NAME: "Saved washer",
        CONF_POWER_SENSOR: "sensor.washer_power",
        CONF_DOOR_SENSOR: "binary_sensor.washer_door",
        CONF_TRACK_LAUNDRY: False,
    }
    hass.states.async_set("sensor.washer_power", "0.25")
    hass.states.async_set("sensor.new_washer_power", "0.5")
    hass.states.async_set("binary_sensor.washer_door", "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=original[CONF_NAME],
        data=original,
        options=CUSTOM_OPTIONS,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}
    flow_id = result["flow_id"]
    submitted = dict(original)
    if scenario != "unchanged":
        submitted[CONF_NAME] = "Renamed washer"
        submitted[CONF_POWER_SENSOR] = "sensor.new_washer_power"
        del submitted[CONF_DOOR_SENSOR]
    if scenario == "duplicate-retry":
        other = MockConfigEntry(
            domain=DOMAIN,
            title="Other washer",
            data={**original, CONF_POWER_SENSOR: "sensor.other_power"},
        )
        other.add_to_hass(hass)
        duplicate = {**submitted, CONF_POWER_SENSOR: "sensor.other_power"}
        result = await hass.config_entries.flow.async_configure(flow_id, duplicate)
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "already_configured"}
        assert result["flow_id"] == flow_id
        markers = {marker.schema: marker for marker in result["data_schema"].schema}
        assert markers[CONF_POWER_SENSOR].description == {
            "suggested_value": "sensor.other_power"
        }
        assert entry.data == original
        assert entry.title == original[CONF_NAME]
        assert entry.options == CUSTOM_OPTIONS
        assert entry.runtime_data is runtime
    result = await hass.config_entries.flow.async_configure(flow_id, submitted)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == submitted
    assert entry.title == submitted[CONF_NAME]
    assert entry.options == CUSTOM_OPTIONS
    assert entry.state is ConfigEntryState.LOADED
    if scenario == "unchanged":
        assert entry.runtime_data is runtime
    else:
        assert entry.runtime_data is not runtime


async def test_invalid_user_input_can_be_corrected(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """HA rejects malformed input before the integration creates an entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow_id = result["flow_id"]
    data = {
        CONF_NAME: "Washer",
        CONF_POWER_SENSOR: "not an entity id",
        CONF_TRACK_LAUNDRY: False,
    }
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(flow_id, data)
    assert not hass.config_entries.async_entries(DOMAIN)
    data[CONF_POWER_SENSOR] = "sensor.washer_power"
    result = await hass.config_entries.flow.async_configure(flow_id, data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == data
    assert result["title"] == data[CONF_NAME]


@pytest.mark.parametrize("with_current", [False, True])
async def test_options_error_retry_preserves_loaded_entry(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    with_current: bool,
) -> None:
    """An invalid form leaves options/runtime intact; correction reloads."""
    data = {
        CONF_NAME: "Washer",
        CONF_POWER_SENSOR: "sensor.washer_power",
        CONF_TRACK_LAUNDRY: False,
    }
    initial_options = dict(CUSTOM_OPTIONS)
    hass.states.async_set("sensor.washer_power", "0.25")
    if with_current:
        data[CONF_CURRENT_SENSOR] = "sensor.washer_current"
        initial_options[CONF_CURRENT_ACTIVITY_THRESHOLD] = 0.1
        hass.states.async_set("sensor.washer_current", "0.0")
    entry = MockConfigEntry(
        domain=DOMAIN, title="Washer", data=data, options=initial_options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = result["flow_id"]
    invalid = {
        **initial_options,
        CONF_ACTIVITY_THRESHOLD: 20.0,
        CONF_START_THRESHOLD: 10.0,
    }
    result = await hass.config_entries.options.async_configure(flow_id, invalid)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_ACTIVITY_THRESHOLD: "activity_threshold_above_start"
    }
    assert result["flow_id"] == flow_id
    assert result["data_schema"]({}) == invalid
    assert entry.options == initial_options
    assert entry.data == data
    assert entry.runtime_data is runtime
    submitted = {**initial_options, CONF_ACTIVITY_THRESHOLD: 5.5}
    if with_current:
        submitted[CONF_CURRENT_ACTIVITY_THRESHOLD] = 0.2
    result = await hass.config_entries.options.async_configure(flow_id, submitted)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == submitted
    assert entry.options == submitted
    assert entry.data == data
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not runtime
    assert entry.runtime_data.activity_detector.activity_threshold == 5.5
    if with_current:
        assert entry.runtime_data.activity_detector.current_activity_threshold == 0.2
