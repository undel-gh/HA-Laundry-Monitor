"""Test Laundry Monitor Options Flow."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.laundry_monitor.const import (
    CONF_ACTIVITY_THRESHOLD,
    CONF_ARMING_TIMEOUT,
    CONF_CURRENT_ACTIVITY_THRESHOLD,
    CONF_CURRENT_SENSOR,
    CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
    CONF_ELECTRICAL_SPIN_MIN_COVERAGE,
    CONF_ELECTRICAL_SPIN_POWER_THRESHOLD,
    CONF_ELECTRICAL_SPIN_WINDOW,
    CONF_FINISH_CONFIRMATION,
    CONF_FINISHED_RETENTION,
    CONF_HEATED_CYCLE_MIN_TIME,
    CONF_HEATING_CONFIRMATION,
    CONF_HEATING_OBSERVATION,
    CONF_HEATING_POWER_THRESHOLD,
    CONF_HYBRID_SPIN_ENABLED,
    CONF_HYBRID_SPIN_REQUIRED_EVENTS,
    CONF_POWER_SENSOR,
    CONF_POWER_UNAVAILABLE_GRACE,
    CONF_RUNNING_FINISH_CONFIRMATION,
    CONF_SNAPSHOT_MAX_AGE,
    CONF_SPIN_ACTIVITY_MAX_AGE,
    CONF_SPIN_MIN_CYCLE_TIME,
    CONF_SPIN_REQUIRED_EVENTS,
    CONF_SPIN_WINDOW,
    CONF_START_CONFIRMATION,
    CONF_START_THRESHOLD,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DEFAULT_ACTIVITY_THRESHOLD,
    DEFAULT_ARMING_TIMEOUT,
    DEFAULT_CURRENT_ACTIVITY_THRESHOLD,
    DEFAULT_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
    DEFAULT_ELECTRICAL_SPIN_MIN_COVERAGE,
    DEFAULT_ELECTRICAL_SPIN_WINDOW,
    DEFAULT_FINISH_CONFIRMATION,
    DEFAULT_FINISHED_RETENTION,
    DEFAULT_HEATED_CYCLE_MIN_TIME,
    DEFAULT_HEATING_CONFIRMATION,
    DEFAULT_HEATING_OBSERVATION,
    DEFAULT_HYBRID_SPIN_ENABLED,
    DEFAULT_HYBRID_SPIN_REQUIRED_EVENTS,
    DEFAULT_POWER_UNAVAILABLE_GRACE,
    DEFAULT_RUNNING_FINISH_CONFIRMATION,
    DEFAULT_SNAPSHOT_MAX_AGE,
    DEFAULT_SPIN_ACTIVITY_MAX_AGE,
    DEFAULT_SPIN_MIN_CYCLE_TIME,
    DEFAULT_SPIN_REQUIRED_EVENTS,
    DEFAULT_SPIN_WINDOW,
    DEFAULT_START_CONFIRMATION,
    DEFAULT_START_THRESHOLD,
    DOMAIN,
)

from ._ha_compat import MockConfigEntry

DEFAULT_OPTIONS = {
    CONF_ACTIVITY_THRESHOLD: DEFAULT_ACTIVITY_THRESHOLD,
    CONF_START_THRESHOLD: DEFAULT_START_THRESHOLD,
    CONF_START_CONFIRMATION: DEFAULT_START_CONFIRMATION,
    CONF_SPIN_REQUIRED_EVENTS: DEFAULT_SPIN_REQUIRED_EVENTS,
    CONF_SPIN_WINDOW: DEFAULT_SPIN_WINDOW,
    CONF_SPIN_MIN_CYCLE_TIME: DEFAULT_SPIN_MIN_CYCLE_TIME,
    CONF_SPIN_ACTIVITY_MAX_AGE: DEFAULT_SPIN_ACTIVITY_MAX_AGE,
    CONF_ELECTRICAL_SPIN_WINDOW: DEFAULT_ELECTRICAL_SPIN_WINDOW,
    CONF_ELECTRICAL_SPIN_MIN_COVERAGE: DEFAULT_ELECTRICAL_SPIN_MIN_COVERAGE,
    CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE: DEFAULT_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
    CONF_HEATING_CONFIRMATION: DEFAULT_HEATING_CONFIRMATION,
    CONF_HEATING_OBSERVATION: DEFAULT_HEATING_OBSERVATION,
    CONF_HEATED_CYCLE_MIN_TIME: DEFAULT_HEATED_CYCLE_MIN_TIME,
    CONF_HYBRID_SPIN_ENABLED: DEFAULT_HYBRID_SPIN_ENABLED,
    CONF_HYBRID_SPIN_REQUIRED_EVENTS: DEFAULT_HYBRID_SPIN_REQUIRED_EVENTS,
    CONF_FINISH_CONFIRMATION: DEFAULT_FINISH_CONFIRMATION,
    CONF_RUNNING_FINISH_CONFIRMATION: (DEFAULT_RUNNING_FINISH_CONFIRMATION),
    CONF_ARMING_TIMEOUT: DEFAULT_ARMING_TIMEOUT,
    CONF_FINISHED_RETENTION: DEFAULT_FINISHED_RETENTION,
    CONF_POWER_UNAVAILABLE_GRACE: DEFAULT_POWER_UNAVAILABLE_GRACE,
    CONF_SNAPSHOT_MAX_AGE: DEFAULT_SNAPSHOT_MAX_AGE,
}

CUSTOM_OPTIONS = {
    CONF_ACTIVITY_THRESHOLD: 4.5,
    CONF_START_THRESHOLD: 12.5,
    CONF_START_CONFIRMATION: 45,
    CONF_SPIN_REQUIRED_EVENTS: 4,
    CONF_SPIN_WINDOW: 240,
    CONF_SPIN_MIN_CYCLE_TIME: 900,
    CONF_SPIN_ACTIVITY_MAX_AGE: 150,
    CONF_ELECTRICAL_SPIN_WINDOW: 30,
    CONF_ELECTRICAL_SPIN_MIN_COVERAGE: 20,
    CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE: 47,
    CONF_HEATING_CONFIRMATION: 40,
    CONF_HEATING_OBSERVATION: 360,
    CONF_HEATED_CYCLE_MIN_TIME: 1200,
    CONF_HYBRID_SPIN_ENABLED: False,
    CONF_HYBRID_SPIN_REQUIRED_EVENTS: 2,
    CONF_FINISH_CONFIRMATION: 240,
    CONF_RUNNING_FINISH_CONFIRMATION: 900,
    CONF_ARMING_TIMEOUT: 1200,
    CONF_FINISHED_RETENTION: 420,
    CONF_POWER_UNAVAILABLE_GRACE: 90,
    CONF_SNAPSHOT_MAX_AGE: 43200,
}


def _create_entry(
    *,
    options: dict[str, bool | int | float] | None = None,
    with_current: bool = False,
    with_vibration: bool = False,
) -> MockConfigEntry:
    """Create a Laundry Monitor test entry."""
    data = {
        CONF_NAME: "Washing Machine",
        CONF_POWER_SENSOR: "sensor.washing_machine_power",
        CONF_TRACK_LAUNDRY: False,
    }
    if with_current:
        data[CONF_CURRENT_SENSOR] = "sensor.washing_machine_current"
    if with_vibration:
        data[CONF_VIBRATION_SENSOR] = "binary_sensor.washing_machine_vibration"
    return MockConfigEntry(
        domain=DOMAIN,
        title="Washing Machine",
        data=data,
        options=options or {},
    )


async def test_options_flow_shows_defaults(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test all detector and lifecycle defaults."""
    entry = _create_entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["errors"] == {}
    assert result["data_schema"]({}) == DEFAULT_OPTIONS


async def test_options_flow_shows_saved_values(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test existing options are used as form defaults."""
    entry = _create_entry(options=CUSTOM_OPTIONS)
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] is FlowResultType.FORM
    assert result["data_schema"]({}) == CUSTOM_OPTIONS


async def test_activity_threshold_cannot_exceed_start_threshold(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test validation of the two power thresholds."""
    entry = _create_entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_ACTIVITY_THRESHOLD: 20.0,
            CONF_START_THRESHOLD: 10.0,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_ACTIVITY_THRESHOLD: "activity_threshold_above_start"
    }
    assert entry.options == {}


async def test_electrical_coverage_cannot_exceed_window(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test electrical coverage cannot exceed its rolling window."""
    entry = _create_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_ELECTRICAL_SPIN_WINDOW: 20,
            CONF_ELECTRICAL_SPIN_MIN_COVERAGE: 21,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_ELECTRICAL_SPIN_MIN_COVERAGE: "electrical_spin_coverage_above_window"
    }


async def test_hybrid_requires_vibration_sensor(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test hybrid confirmation cannot be enabled without vibration."""
    entry = _create_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_HYBRID_SPIN_ENABLED: True,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HYBRID_SPIN_ENABLED: "hybrid_spin_requires_vibration_sensor"
    }


async def test_hybrid_requires_power_threshold(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test hybrid confirmation requires a machine-specific power threshold."""
    entry = _create_entry(with_vibration=True)
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {**DEFAULT_OPTIONS, CONF_HYBRID_SPIN_ENABLED: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HYBRID_SPIN_ENABLED: "hybrid_spin_requires_power_threshold"
    }


async def test_hybrid_requires_heating_threshold(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test hybrid confirmation fails closed without heating calibration."""
    entry = _create_entry(with_vibration=True)
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_HYBRID_SPIN_ENABLED: True,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HYBRID_SPIN_ENABLED: "hybrid_spin_requires_heating_threshold"
    }


async def test_heating_threshold_must_exceed_spin_threshold(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test heater threshold must be above the electrical spin threshold."""
    entry = _create_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
            CONF_HEATING_POWER_THRESHOLD: 100.0,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HEATING_POWER_THRESHOLD: "heating_threshold_not_above_spin"
    }


async def test_heating_confirmation_cannot_exceed_observation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test heater confirmation fits inside the observation budget."""
    entry = _create_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_HEATING_CONFIRMATION: 301,
            CONF_HEATING_OBSERVATION: 300,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HEATING_CONFIRMATION: "heating_confirmation_above_observation"
    }


async def test_heated_cycle_min_cannot_be_below_spin_min(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test heated-cycle gating cannot weaken the normal hybrid timing gate."""
    entry = _create_entry(with_vibration=True)
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_HYBRID_SPIN_ENABLED: True,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
            CONF_HEATING_POWER_THRESHOLD: 1000.0,
            CONF_HEATED_CYCLE_MIN_TIME: DEFAULT_SPIN_MIN_CYCLE_TIME - 1,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HEATED_CYCLE_MIN_TIME: "heated_cycle_min_below_spin_min"
    }


async def test_hybrid_events_must_be_reduced(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test hybrid vibration requirement must be below vibration-only."""
    entry = _create_entry(with_vibration=True)
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **DEFAULT_OPTIONS,
            CONF_HYBRID_SPIN_ENABLED: True,
            CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: 100.0,
            CONF_HEATING_POWER_THRESHOLD: 1000.0,
            CONF_HYBRID_SPIN_REQUIRED_EVENTS: DEFAULT_SPIN_REQUIRED_EVENTS,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_HYBRID_SPIN_REQUIRED_EVENTS: "hybrid_spin_events_not_reduced"
    }


async def test_options_are_saved_and_entry_is_reloaded(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test saved lifecycle settings recreate runtime modules."""
    hass.states.async_set("sensor.washing_machine_power", "0.25")
    entry = _create_entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    original_runtime = entry.runtime_data

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        CUSTOM_OPTIONS,
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == CUSTOM_OPTIONS
    assert entry.options == CUSTOM_OPTIONS
    assert entry.state is ConfigEntryState.LOADED

    runtime = entry.runtime_data
    assert runtime is not original_runtime
    assert runtime.activity_detector.activity_threshold == 4.5
    assert runtime.activity_detector.start_threshold == 12.5
    assert runtime.start_confirmation_seconds == 45
    assert runtime.spin_detector.required_events == 4
    assert runtime.spin_detector.window_seconds == 240
    assert runtime.spin_detector.min_cycle_seconds == 900
    assert runtime.spin_detector.activity_max_age_seconds == 150
    assert runtime.electrical_spin_detector.window_seconds == 30
    assert runtime.electrical_spin_detector.min_coverage_seconds == 20
    assert original_runtime.electrical_spin_detector.max_source_age_seconds == 30
    assert original_runtime.heating_detector.max_source_age_seconds == 30
    assert runtime.electrical_spin_detector.max_source_age_seconds == 47
    assert runtime.heating_detector.max_source_age_seconds == 47
    assert runtime._snapshot().heating_max_source_age_seconds == 47
    assert runtime.electrical_spin_detector.power_threshold_w is None
    assert runtime.electrical_spin_detector.current_threshold_a is None
    assert runtime.heating_detector.power_threshold_w is None
    assert runtime.heating_detector.confirmation_seconds == 40
    assert runtime.heating_detector.observation_seconds == 360
    assert runtime.heated_cycle_min_seconds == 1200
    assert runtime.hybrid_spin_enabled is False
    assert runtime.hybrid_spin_required_events == 2
    assert runtime.finish_detector.confirmation_seconds == 240
    assert runtime.running_finish_detector.confirmation_seconds == 900
    assert runtime.arming_timeout_seconds == 1200
    assert runtime.finished_retention_seconds == 420
    assert runtime.power_unavailable_grace_seconds == 90
    assert runtime.snapshot_max_age_seconds == 43200


async def test_current_threshold_is_shown_only_when_configured(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test current threshold follows the optional source selection."""
    power_only = _create_entry()
    power_only.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(power_only.entry_id)
    assert CONF_CURRENT_ACTIVITY_THRESHOLD not in {
        marker.schema for marker in result["data_schema"].schema
    }

    current_entry = _create_entry(with_current=True)
    current_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(current_entry.entry_id)
    defaults = result["data_schema"]({})
    assert (
        defaults[CONF_CURRENT_ACTIVITY_THRESHOLD] == DEFAULT_CURRENT_ACTIVITY_THRESHOLD
    )


async def test_current_threshold_is_saved_and_loaded(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test current threshold configures the runtime detector."""
    hass.states.async_set("sensor.washing_machine_power", "0.25")
    hass.states.async_set("sensor.washing_machine_current", "0.0")
    entry = _create_entry(with_current=True)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    submitted = {
        **DEFAULT_OPTIONS,
        CONF_CURRENT_ACTIVITY_THRESHOLD: 0.2,
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        submitted,
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_CURRENT_ACTIVITY_THRESHOLD] == 0.2
    assert entry.runtime_data.activity_detector.current_activity_threshold == 0.2
