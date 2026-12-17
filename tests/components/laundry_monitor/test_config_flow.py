"""Test the Laundry Monitor config flow."""

from __future__ import annotations

import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.data_entry_flow import FlowManagerIndexView

from custom_components.laundry_monitor.config_flow import (
    _config_schema,
    _entity_selector,
)
from custom_components.laundry_monitor.const import (
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_ELECTRICAL_SPIN_POWER_THRESHOLD,
    CONF_ENERGY_SENSOR,
    CONF_HYBRID_SPIN_ENABLED,
    CONF_LEAK_SENSOR,
    CONF_PLUG_SWITCH,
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


@pytest.mark.parametrize(
    ("domain", "device_class", "expected_filter"),
    [
        ("switch", None, {"domain": ["switch"]}),
        ("sensor", "power", {"domain": ["sensor"], "device_class": ["power"]}),
        (
            "binary_sensor",
            ["door", "opening"],
            {"domain": ["binary_sensor"], "device_class": ["door", "opening"]},
        ),
    ],
    ids=["omitted", "single", "multiple"],
)
def test_entity_selector_nested_filter_contract(
    domain: str,
    device_class: str | list[str] | None,
    expected_filter: dict[str, list[str]],
) -> None:
    """Preserve nested metadata and existing HA selection validation."""
    selector = _entity_selector(domain=domain, device_class=device_class)
    assert selector.serialize() == {
        "selector": {
            "entity": {
                "filter": [expected_filter],
                "multiple": False,
                "reorder": False,
            }
        }
    }
    assert selector(f"{domain}.example") == f"{domain}.example"
    # Nested filter metadata does not enforce the domain on the backend.
    assert selector("light.other") == "light.other"
    with pytest.raises(vol.Invalid):
        selector("not an entity id")


@pytest.mark.parametrize("reconfigure", [False, True], ids=["user", "reconfigure"])
async def test_entity_filters_in_serialized_config_form(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    reconfigure: bool,
) -> None:
    """Check all seven selectors through the real HA flow serializer."""
    filters = {
        CONF_POWER_SENSOR: ("sensor", ["power"]),
        CONF_CURRENT_SENSOR: ("sensor", ["current"]),
        CONF_DOOR_SENSOR: ("binary_sensor", ["door", "opening"]),
        CONF_VIBRATION_SENSOR: ("binary_sensor", ["vibration"]),
        CONF_LEAK_SENSOR: ("binary_sensor", ["moisture"]),
        CONF_ENERGY_SENSOR: ("sensor", ["energy"]),
        CONF_PLUG_SWITCH: ("switch", None),
    }
    saved = {
        key: f"{domain}.washer_{index}"
        for index, (key, (domain, _classes)) in enumerate(filters.items())
    }
    context = {"source": config_entries.SOURCE_USER}
    if reconfigure:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Saved washer",
            data={CONF_NAME: "Saved washer", CONF_TRACK_LAUNDRY: True, **saved},
        )
        entry.add_to_hass(hass)
        context = {
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        }
    result = await hass.config_entries.flow.async_init(DOMAIN, context=context)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}
    markers = {
        marker.schema: (marker, selector)
        for marker, selector in result["data_schema"].schema.items()
    }
    fields = FlowManagerIndexView(hass.config_entries.flow)._prepare_result_json(
        result
    )["data_schema"]
    serialized = {field["name"]: field for field in fields}
    assert list(serialized) == [CONF_NAME, *filters, CONF_TRACK_LAUNDRY]
    for key, (domain, classes) in filters.items():
        expected_filter = {"domain": [domain]}
        if classes is not None:
            expected_filter["device_class"] = classes
        marker, selector = markers[key]
        marker_type = vol.Required if key == CONF_POWER_SENSOR else vol.Optional
        assert isinstance(marker, marker_type)
        assert marker.description == {
            "suggested_value": saved[key] if reconfigure else None
        }
        expected = {
            "entity": {
                "filter": [expected_filter],
                "multiple": False,
                "reorder": False,
            }
        }
        assert selector.serialize()["selector"] == expected
        assert serialized[key]["selector"] == expected
        assert selector(saved[key]) == saved[key]
