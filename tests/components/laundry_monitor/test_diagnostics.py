"""Test Laundry Monitor diagnostics."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import timedelta
from types import UnionType
from typing import NotRequired, TypeAliasType, Union, get_args, get_origin, is_typeddict

import pytest
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_NAME,
    STATE_OFF,
    UnitOfElectricCurrent,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from custom_components.laundry_monitor.const import (
    CONF_ACTIVITY_THRESHOLD,
    CONF_CURRENT_ACTIVITY_THRESHOLD,
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_ELECTRICAL_SPIN_CURRENT_THRESHOLD,
    CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
    CONF_ELECTRICAL_SPIN_POWER_THRESHOLD,
    CONF_ENERGY_SENSOR,
    CONF_HEATING_POWER_THRESHOLD,
    CONF_HYBRID_SPIN_ENABLED,
    CONF_LEAK_SENSOR,
    CONF_PLUG_SWITCH,
    CONF_POWER_SENSOR,
    CONF_START_THRESHOLD,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
    EVENT_CYCLE_FINISHED,
    EVENT_CYCLE_STARTED,
    EVENT_FINAL_SPIN_DETECTED,
    EVENT_MACHINE_UNLOADED,
    EVENT_STATE_CHANGED,
    REASON_POWER_ABOVE_START_THRESHOLD,
    REASON_STATE_RECOVERY_FALLBACK,
    REASON_STATE_RESTORED,
    LaundryCycleState,
)
from custom_components.laundry_monitor.diagnostic_privacy import (
    REDACTED,
    SourceAliases,
    safe_snapshot,
)
from custom_components.laundry_monitor.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)
from custom_components.laundry_monitor.repairs import required_source_issue_id
from custom_components.laundry_monitor.storage import (
    STORAGE_KEY,
    STORAGE_VERSION,
    RuntimeSnapshot,
)

from ._ha_compat import MockConfigEntry


async def _async_setup_entry(
    hass: HomeAssistant,
    *,
    power_state: str = "0.25",
    power_unit: str | None = "W",
    current_state: str = "0.25",
    current_unit: str | None = "A",
    include_energy: bool = False,
    extra_data: dict | None = None,
    extra_options: dict | None = None,
    title: str = "Washing Machine",
) -> MockConfigEntry:
    """Set up a configured Laundry Monitor entry with selected source units."""
    power_attrs = {"device_class": "power", "state_class": "measurement"}
    if power_unit is not None:
        power_attrs[ATTR_UNIT_OF_MEASUREMENT] = power_unit
    hass.states.async_set("sensor.washing_machine_power", power_state, power_attrs)

    current_attrs = {"device_class": "current", "state_class": "measurement"}
    if current_unit is not None:
        current_attrs[ATTR_UNIT_OF_MEASUREMENT] = current_unit
    hass.states.async_set(
        "sensor.washing_machine_current", current_state, current_attrs
    )
    hass.states.async_set(
        "binary_sensor.washing_machine_door",
        STATE_OFF,
        {"device_class": "door"},
    )
    hass.states.async_set(
        "binary_sensor.washing_machine_vibration",
        STATE_OFF,
        {"device_class": "vibration"},
    )

    data = {
        CONF_NAME: "Washing Machine",
        CONF_POWER_SENSOR: "sensor.washing_machine_power",
        CONF_CURRENT_SENSOR: "sensor.washing_machine_current",
        CONF_DOOR_SENSOR: "binary_sensor.washing_machine_door",
        CONF_VIBRATION_SENSOR: "binary_sensor.washing_machine_vibration",
        CONF_TRACK_LAUNDRY: True,
    }
    if include_energy:
        hass.states.async_set(
            "sensor.washing_machine_energy",
            "12",
            {ATTR_UNIT_OF_MEASUREMENT: "kWh"},
        )
        data[CONF_ENERGY_SENSOR] = "sensor.washing_machine_energy"

    data[CONF_NAME] = title
    data.update(extra_data or {})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        data=data,
        options={
            CONF_ACTIVITY_THRESHOLD: 4.5,
            CONF_CURRENT_ACTIVITY_THRESHOLD: 0.2,
            CONF_START_THRESHOLD: 12.5,
            **(extra_options or {}),
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.async_set_cycle_state(
        LaundryCycleState.RUNNING,
        "test_started",
    )
    await hass.async_block_till_done()
    return entry


async def test_config_entry_diagnostics(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test config-entry diagnostics data."""
    entry = await _async_setup_entry(hass)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["config_entry"]["title"] == REDACTED
    assert diagnostics["required_sources_unavailable"] == []

    power = diagnostics["sources"][CONF_POWER_SENSOR]
    assert power["configured"] is True
    assert power["required"] is True
    assert power["available"] is True
    assert power["state"] == "0.25"

    current = diagnostics["sources"][CONF_CURRENT_SENSOR]
    assert current["configured"] is True
    assert current["required"] is False
    assert current["available"] is True
    assert current["state"] == "0.25"

    assert diagnostics["sources"][CONF_DOOR_SENSOR]["required"] is False
    assert diagnostics["sources"][CONF_VIBRATION_SENSOR]["required"] is False

    assert diagnostics["runtime"]["cycle_state"] == "running"
    assert diagnostics["runtime"]["current"] == 0.25
    assert diagnostics["runtime"]["laundry_present"] is True
    assert diagnostics["detectors"]["activity"]["activity_threshold"] == 4.5
    assert diagnostics["detectors"]["activity"]["current_activity_threshold"] == 0.2
    assert diagnostics["detectors"]["activity"]["current_activity_detected"] is True
    assert diagnostics["detectors"]["activity"]["active_sources"] == ["current"]
    electrical = diagnostics["detectors"]["spin"]["electrical_candidate"]
    assert electrical["max_source_age_seconds"] == 30
    assert electrical["power_source_fresh"] is True
    assert electrical["current_source_fresh"] is True

    heating = diagnostics["detectors"]["spin"]["heating"]
    assert heating["state"] == "unknown"
    assert heating["active"] is False
    assert heating["power_threshold_w"] is None
    assert heating["confirmation_seconds"] == 30
    assert heating["observation_seconds"] == 300
    assert heating["heated_cycle_min_seconds"] == 900
    assert heating["max_source_age_seconds"] == 30

    assert (
        diagnostics["detectors"]["finish"]["running_fallback_confirmation_seconds"]
        == entry.runtime_data.running_finish_detector.confirmation_seconds
    )
    assert (
        diagnostics["detectors"]["lifecycle"]["arming_timeout_seconds"]
        == entry.runtime_data.arming_timeout_seconds
    )

    snapshot = diagnostics["storage_snapshot"]
    assert snapshot is not None
    assert snapshot["cycle_state"] == "running"


async def test_device_diagnostics(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test diagnostics from the logical device page."""
    entry = await _async_setup_entry(hass)
    device_registry = dr.async_get(hass)
    # Core 2026.6 uses the identifiers lookup; newer Core provides this
    # dedicated method and deprecates the older async_get_device API.
    if hasattr(device_registry, "async_get_device_by_identifier"):
        device = device_registry.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id),
            entry.entry_id,
        )
    else:
        device = device_registry.async_get_device(
            identifiers={(DOMAIN, entry.entry_id)}
        )
    assert device is not None

    diagnostics = await async_get_device_diagnostics(
        hass,
        entry,
        device,
    )

    assert diagnostics["device"]["name"] == REDACTED
    assert diagnostics["runtime"]["cycle_state"] == "running"


async def test_optional_unavailable_source_is_reported_as_degraded(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test optional source failure is visible but not required."""
    entry = await _async_setup_entry(hass)

    hass.states.async_set(
        "sensor.washing_machine_current",
        "unavailable",
    )
    hass.states.async_set(
        "binary_sensor.washing_machine_door",
        "unavailable",
    )
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["required_sources_unavailable"] == []
    current = diagnostics["sources"][CONF_CURRENT_SENSOR]
    assert current["required"] is False
    assert current["available"] is False

    door = diagnostics["sources"][CONF_DOOR_SENSOR]
    assert door["required"] is False
    assert door["available"] is False


async def test_invalid_power_is_reported_as_required_unavailable(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test diagnostics agree with runtime numeric validation."""
    entry = await _async_setup_entry(hass)
    hass.states.async_set("sensor.washing_machine_power", "not-a-number")
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["required_sources_unavailable"] == [CONF_POWER_SENSOR]
    assert diagnostics["sources"][CONF_POWER_SENSOR]["available"] is False


@pytest.mark.parametrize(
    ("raw", "unit"),
    [
        ("45", "V"),
        ("45", "VA"),
        ("45", "kw"),
        ("1e308", UnitOfPower.KILO_WATT),
        ("invalid", UnitOfPower.WATT),
    ],
)
async def test_required_power_diagnostics_match_runtime_and_repairs_at_setup(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    raw: str,
    unit: str,
) -> None:
    """Unusable numeric power must appear unavailable in every subsystem."""
    entry = await _async_setup_entry(hass, power_state=raw, power_unit=unit)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_POWER_SENSOR]

    assert source["available"] is False
    assert source["entity_available"] is True
    assert source["state"] == (REDACTED if raw == "invalid" else raw)
    assert source["attributes"][ATTR_UNIT_OF_MEASUREMENT] == unit
    assert source["last_changed"] is not None
    assert source["last_updated"] is not None
    assert diagnostics["required_sources_unavailable"] == [CONF_POWER_SENSOR]
    assert entry.runtime_data.power is None
    assert (
        ir.async_get(hass).async_get_issue(
            DOMAIN, required_source_issue_id(entry.entry_id, CONF_POWER_SENSOR)
        )
        is not None
    )


@pytest.mark.parametrize(
    ("raw", "unit", "expected"),
    [
        ("0", UnitOfPower.WATT, 0.0),
        ("0", UnitOfPower.KILO_WATT, 0.0),
        ("0.045", UnitOfPower.KILO_WATT, 45.0),
        ("250", UnitOfPower.MILLIWATT, 0.25),
        ("45", None, 45.0),
    ],
)
async def test_valid_power_units_remain_available_in_diagnostics(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    raw: str,
    unit: str | None,
    expected: float,
) -> None:
    """Unitless and convertible source values follow the runtime contract."""
    entry = await _async_setup_entry(hass, power_state=raw, power_unit=unit)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_POWER_SENSOR]

    assert source["available"] is True
    assert source["entity_available"] is True
    assert source["state"] == raw
    assert source["attributes"].get(ATTR_UNIT_OF_MEASUREMENT) == unit
    assert entry.runtime_data.power == pytest.approx(expected)
    assert diagnostics["required_sources_unavailable"] == []
    assert (
        ir.async_get(hass).async_get_issue(
            DOMAIN, required_source_issue_id(entry.entry_id, CONF_POWER_SENSOR)
        )
        is None
    )


async def test_diagnostics_and_repairs_follow_power_unit_changes(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """W -> V -> W must update the export, runtime and Repairs together."""
    entry = await _async_setup_entry(
        hass, power_state="45", power_unit=UnitOfPower.WATT
    )
    issue_id = required_source_issue_id(entry.entry_id, CONF_POWER_SENSOR)
    registry = ir.async_get(hass)
    entity_id = "sensor.washing_machine_power"

    assert entry.runtime_data.power == 45.0
    assert registry.async_get_issue(DOMAIN, issue_id) is None

    hass.states.async_set(entity_id, "45", {ATTR_UNIT_OF_MEASUREMENT: "V"})
    await hass.async_block_till_done()

    bad = await async_get_config_entry_diagnostics(hass, entry)
    assert bad["sources"][CONF_POWER_SENSOR]["available"] is False
    assert bad["sources"][CONF_POWER_SENSOR]["entity_available"] is True
    assert bad["required_sources_unavailable"] == [CONF_POWER_SENSOR]
    assert entry.runtime_data.power is None
    assert registry.async_get_issue(DOMAIN, issue_id) is not None

    hass.states.async_set(
        entity_id,
        "45",
        {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT},
    )
    await hass.async_block_till_done()

    good = await async_get_config_entry_diagnostics(hass, entry)
    assert good["sources"][CONF_POWER_SENSOR]["available"] is True
    assert good["required_sources_unavailable"] == []
    assert entry.runtime_data.power == 45.0
    assert registry.async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.parametrize(
    ("raw", "unit", "expected"),
    [
        ("500", UnitOfElectricCurrent.MILLIAMPERE, 0.5),
        ("0.25", UnitOfElectricCurrent.AMPERE, 0.25),
        ("0", UnitOfElectricCurrent.AMPERE, 0.0),
        ("0.4", None, 0.4),
    ],
)
async def test_valid_optional_current_units(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    raw: str,
    unit: str | None,
    expected: float,
) -> None:
    """Optional current uses A, mA or a legacy unitless value."""
    entry = await _async_setup_entry(hass, current_state=raw, current_unit=unit)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_CURRENT_SENSOR]

    assert source["available"] is True
    assert source["entity_available"] is True
    assert source["state"] == raw
    assert entry.runtime_data.current == pytest.approx(expected)
    assert diagnostics["required_sources_unavailable"] == []


async def test_invalid_optional_current_unit_is_degraded_not_required(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """A numeric but incompatible current unit is not usable evidence."""
    entry = await _async_setup_entry(hass, current_state="500", current_unit="V")
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_CURRENT_SENSOR]

    assert source["available"] is False
    assert source["entity_available"] is True
    assert source["state"] == "500"
    assert source["attributes"][ATTR_UNIT_OF_MEASUREMENT] == "V"
    assert entry.runtime_data.current is None
    assert entry.runtime_data.power == pytest.approx(0.25)
    assert diagnostics["required_sources_unavailable"] == []


async def test_energy_keeps_independent_numeric_validation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """The optional energy source is not converted as power/current."""
    entry = await _async_setup_entry(hass, include_energy=True)
    assert entry.runtime_data.energy_unit == "kWh"

    hass.states.async_set(
        "sensor.washing_machine_energy",
        "12.5",
        {ATTR_UNIT_OF_MEASUREMENT: "V"},
    )
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_ENERGY_SENSOR]
    assert source["available"] is True
    assert source["entity_available"] is True
    assert source["state"] == "12.5"
    assert source["attributes"][ATTR_UNIT_OF_MEASUREMENT] == "V"
    assert entry.runtime_data.energy == 12.5
    assert entry.runtime_data.energy_unit == "V"


async def test_unknown_entity_state_stays_unavailable(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Unknown is not HA-available or detector-usable."""
    entry = await _async_setup_entry(hass)
    hass.states.async_set("sensor.washing_machine_power", "unknown")
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    source = diagnostics["sources"][CONF_POWER_SENSOR]
    assert source["entity_available"] is False
    assert source["available"] is False
    assert source["state"] == "unknown"
    assert diagnostics["required_sources_unavailable"] == [CONF_POWER_SENSOR]


async def test_privacy_on_both_exports_without_mutation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Both exporters hide private data and preserve local source identity."""
    entry = await _async_setup_entry(
        hass,
        title="private_household_title",
        include_energy=True,
        extra_data={
            CONF_LEAK_SENSOR: "binary_sensor.private_missing",
            CONF_PLUG_SWITCH: "switch.private_plug",
            "future_private_config": {"token": "private_nested_config"},
        },
        extra_options={
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_DOOR_SENSOR: "binary_sensor.washing_machine_door",
            "future_private_option": ["private_nested_option"],
        },
    )
    hass.states.async_set(
        "switch.private_plug",
        "private_state",
        {
            "device_class": {"nested": "private_class"},
            "state_class": "private_state_class",
            "unit_of_measurement": "private_unit",
            "friendly_name": "private_friendly_name",
        },
    )
    hass.states.async_set(
        "sensor.washing_machine_energy",
        "12",
        {ATTR_UNIT_OF_MEASUREMENT: "private_energy_unit"},
    )
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    runtime.last_transition_reason = "private_reason"
    runtime.last_rejected_transition = "running->armed:private_rejection"
    runtime.cycle_energy_unit = "private_cycle_unit"
    runtime.last_cycle_energy_unit = "private_last_unit"

    registry = dr.async_get(hass)
    if hasattr(registry, "async_get_device_by_identifier"):
        device = registry.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
    else:
        device = registry.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert device is not None
    device = registry.async_update_device(
        device.id, name_by_user="private_device_override"
    )
    original_data = deepcopy(dict(entry.data))
    original_options = deepcopy(dict(entry.options))
    original_snapshot = await runtime.state_store.async_get(entry.entry_id)
    for result in (
        await async_get_config_entry_diagnostics(hass, entry),
        await async_get_device_diagnostics(hass, entry, device),
    ):
        serialized = json.dumps(result)
        for secret in (
            "private_",
            "sensor.washing_machine_power",
            "sensor.washing_machine_current",
            "binary_sensor.washing_machine_door",
            "binary_sensor.washing_machine_vibration",
            "sensor.washing_machine_energy",
            entry.entry_id,
            device.id,
        ):
            assert secret not in serialized
        config = result["config_entry"]
        assert config["title"] == config["data"][CONF_NAME] == REDACTED
        assert config["options"][CONF_ACTIVITY_THRESHOLD] == 4.5
        assert config["data"][CONF_TRACK_LAUNDRY] is True
        assert "future_private_config" not in config["data"]
        assert "future_private_option" not in config["options"]
        sources = result["sources"]
        aliases = [source["entity_id"] for source in sources.values()]
        assert len(aliases) == len(set(aliases))
        for key, source in sources.items():
            assert source["entity_id"] == config["data"][key]
        for key in (CONF_POWER_SENSOR, CONF_DOOR_SENSOR):
            assert sources[key]["entity_id"] == config["options"][key]
        assert sources[CONF_POWER_SENSOR]["entity_id"].startswith("sensor.")
        assert sources[CONF_LEAK_SENSOR]["configured"] is True
        assert sources[CONF_LEAK_SENSOR]["available"] is False
        assert sources[CONF_LEAK_SENSOR]["state"] is None
        assert sources[CONF_PLUG_SWITCH]["state"] == REDACTED
        assert sources[CONF_PLUG_SWITCH]["attributes"] == {
            "device_class": REDACTED,
            "state_class": REDACTED,
            "unit_of_measurement": REDACTED,
        }
        assert result["runtime"]["last_transition_reason"] == REDACTED
        assert result["runtime"]["last_rejected_transition"] == (
            f"running->armed:{REDACTED}"
        )
        assert result["runtime"]["energy_unit"] == REDACTED
        assert result["runtime"]["statistics"]["cycle_energy_unit"] == REDACTED
        if "device" in result:
            assert result["device"]["name_by_user"] == REDACTED
            assert result["device"]["manufacturer"] == "Laundry Monitor"
    assert dict(entry.data) == original_data
    assert dict(entry.options) == original_options
    assert runtime.last_transition_reason == "private_reason"
    assert runtime.energy_unit == "private_energy_unit"
    assert await runtime.state_store.async_get(entry.entry_id) == original_snapshot


def test_source_alias_collisions_and_invalid_config_values() -> None:
    """Equal IDs share aliases; alias-like real IDs are never emitted."""
    data = {
        CONF_POWER_SENSOR: "sensor.source_1",
        CONF_CURRENT_SENSOR: "sensor.source_1",
        CONF_DOOR_SENSOR: "binary_sensor.private_door",
        CONF_VIBRATION_SENSOR: None,
        CONF_TRACK_LAUNDRY: {"token": "private"},
    }
    options = {
        CONF_POWER_SENSOR: "sensor.private_other",
        CONF_CURRENT_SENSOR: "sensor.source_1",
        CONF_START_THRESHOLD: ["private"],
    }
    aliases = SourceAliases(data, options)
    public = aliases.project(data)
    other = aliases.project(options)
    assert public[CONF_POWER_SENSOR] == public[CONF_CURRENT_SENSOR]
    assert public[CONF_POWER_SENSOR] == other[CONF_CURRENT_SENSOR]
    assert public[CONF_POWER_SENSOR] != "sensor.source_1"
    assert other[CONF_POWER_SENSOR] != public[CONF_POWER_SENSOR]
    assert public[CONF_VIBRATION_SENSOR] is None
    assert public[CONF_TRACK_LAUNDRY] == REDACTED
    assert other[CONF_START_THRESHOLD] == REDACTED
    assert aliases.get("sensor.unregistered") == REDACTED


def test_snapshot_projection_hides_unknown_fields_and_free_text() -> None:
    """Only explicit storage fields and safe typed values leave the export."""
    raw = {
        "cycle_state": "running",
        "last_transition_reason": "private_reason",
        "cycle_energy_unit": "private_energy",
        "last_cycle_energy_unit": "kWh",
        "last_cycle_energy": 0.0,
        "last_cycle_duration": {"private_nested": "private_value"},
        "last_state_change": "2026-01-01T10:00:00+00:00",
        "spin_evidence_timestamps": ["2026-01-01T10:00:00+00:00"],
        "future_field": {"private_id": "private_token"},
    }
    original = deepcopy(raw)
    public = safe_snapshot(raw)
    assert "private_" not in json.dumps(public)
    assert "future_field" not in public
    assert public["last_transition_reason"] == REDACTED
    assert public["cycle_energy_unit"] == REDACTED
    assert public["last_cycle_duration"] == REDACTED
    assert public["last_cycle_energy_unit"] == "kWh"
    assert public["last_cycle_energy"] == 0.0
    assert public["last_state_change"] == raw["last_state_change"]
    assert public["spin_evidence_timestamps"] == raw["spin_evidence_timestamps"]
    assert raw == original


# Wire key order recorded independently of the TypedDict declarations.
_REPORT_KEYS = {
    (): "config_entry sources required_sources_unavailable runtime detectors "
    "storage_snapshot",
    ("config_entry",): "version minor_version title data options",
    ("sources",): "power_sensor current_sensor door_sensor vibration_sensor "
    "leak_sensor energy_sensor plug_switch",
    ("runtime",): "cycle_state state_machine_state last_transition_reason "
    "last_state_change cycle_started_at laundry_present last_unloaded_at "
    "tracking_enabled power current door_open vibration_active leak_detected "
    "energy energy_unit rejected_transition_count last_rejected_transition "
    "statistics",
    ("runtime", "statistics"): "current_cycle_duration last_cycle_duration "
    "cycle_energy_start cycle_energy_unit last_cycle_energy last_cycle_energy_unit "
    "final_spin_detected",
    ("detectors",): "activity spin finish lifecycle",
    ("detectors", "activity"): "start_threshold activity_threshold "
    "current_activity_threshold start_confirmation_seconds activity_detected "
    "power_activity_detected current_activity_detected active_sources "
    "start_candidate last_activity last_power_activity last_current_activity",
    ("detectors", "spin"): "required_events window_seconds min_cycle_seconds "
    "activity_max_age_seconds confidence evidence_count "
    "latest_vibration_evidence_at confirmation_path gate_reason hybrid heating "
    "electrical_candidate",
    ("detectors", "spin", "hybrid"): "enabled required_events variant "
    "effective_min_cycle_seconds",
    ("detectors", "spin", "heating"): "state active detected_at power_threshold_w "
    "confirmation_seconds observation_seconds heated_cycle_min_seconds "
    "max_source_age_seconds observation_coverage_seconds "
    "confirmation_coverage_seconds power_source_fresh",
    ("detectors", "spin", "electrical_candidate"): "experimental candidate "
    "candidate_since candidate_age_seconds heated_min_duration_seconds "
    "window_seconds min_coverage_seconds max_source_age_seconds power_threshold_w "
    "current_threshold_a power_rolling_median current_rolling_median "
    "current_corroborated power_source_fresh current_source_fresh "
    "power_coverage_seconds current_coverage_seconds",
    ("detectors", "finish"): "confirmation_seconds final_spin_confirmation_seconds "
    "running_fallback_confirmation_seconds quiet_since deadline remaining_seconds",
    ("detectors", "lifecycle"): "arming_timeout_seconds finished_retention_seconds "
    "power_unavailable_grace_seconds snapshot_max_age_seconds",
    ("storage_snapshot",): "cycle_state last_transition_reason last_state_change "
    "cycle_started_at last_unloaded_at heating_detected_at laundry_present "
    "final_spin_detected heating_detected heating_not_seen cycle_energy_start "
    "last_cycle_duration last_cycle_energy heating_detector_version "
    "heating_power_threshold_w heating_confirmation_seconds "
    "heating_observation_seconds heating_max_source_age_seconds cycle_energy_unit "
    "last_cycle_energy_unit spin_evidence_timestamps",
}
_SOURCE_REPORT_KEYS = (
    "configured required entity_id available entity_available state last_changed "
    "last_updated attributes"
)


@pytest.mark.parametrize("with_energy", [False, True])
async def test_report_section_order_and_export_parity(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    with_energy: bool,
) -> None:
    """Preserve the complete fixed-section shape and both export contracts."""
    entry = await _async_setup_entry(hass, include_energy=with_energy)
    runtime = entry.runtime_data
    # Hold the only changing statistic in this fixture fixed for exact parity.
    monkeypatch.setattr(
        type(runtime), "current_cycle_duration", property(lambda _: 123.0)
    )
    registry = dr.async_get(hass)
    if hasattr(registry, "async_get_device_by_identifier"):
        device = registry.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
    else:
        device = registry.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert device is not None

    report = await async_get_config_entry_diagnostics(hass, entry)
    device_report = await async_get_device_diagnostics(hass, entry, device)
    assert list(device_report) == [*report, "device"]
    metadata = device_report.pop("device")
    assert list(metadata) == ["name", "name_by_user", "manufacturer", "model"]
    assert json.dumps(device_report, allow_nan=False) == json.dumps(
        report, allow_nan=False
    )
    for path, keys in _REPORT_KEYS.items():
        section = report
        for key in path:
            section = section[key]
        assert list(section) == keys.split(), path
    for source in report["sources"].values():
        assert list(source) == _SOURCE_REPORT_KEYS.split()
    assert report["runtime"]["statistics"]["current_cycle_duration"] == 123.0
    assert report["sources"][CONF_ENERGY_SENSOR]["configured"] is with_energy
    assert "device" not in report


def test_typed_report_schema_matches_wire_keys() -> None:
    """Keep declared sections aligned with the independent key inventory."""
    from custom_components.laundry_monitor import diagnostic_schema as schema

    sections = {
        (): schema.DiagnosticsReport,
        ("config_entry",): schema.ConfigEntryDiagnostics,
        ("runtime",): schema.RuntimeDiagnostics,
        ("runtime", "statistics"): schema.RuntimeStatistics,
        ("detectors",): schema.DetectorDiagnostics,
        ("detectors", "activity"): schema.ActivityDiagnostics,
        ("detectors", "spin"): schema.SpinDiagnostics,
        ("detectors", "spin", "hybrid"): schema.HybridDiagnostics,
        ("detectors", "spin", "heating"): schema.HeatingDiagnostics,
        ("detectors", "spin", "electrical_candidate"): (
            schema.ElectricalCandidateDiagnostics
        ),
        ("detectors", "finish"): schema.FinishDiagnostics,
        ("detectors", "lifecycle"): schema.LifecycleDiagnostics,
    }
    for path, section in sections.items():
        required = _REPORT_KEYS[path].split()
        optional = [] if path else ["device"]
        assert list(section.__annotations__) == required + optional
        assert section.__required_keys__ == frozenset(required)
        assert section.__optional_keys__ == frozenset(optional)

    source_keys = _SOURCE_REPORT_KEYS.split()
    assert list(schema.SourceDiagnostics.__annotations__) == source_keys
    assert schema.SourceDiagnostics.__required_keys__ == frozenset(source_keys)
    assert schema.SourceDiagnostics.__optional_keys__ == frozenset()


def _matches_wire_type(value, annotation) -> bool:
    """Check decoded JSON against declared types without bool/int coercion."""
    if isinstance(annotation, TypeAliasType):
        return _matches_wire_type(value, annotation.__value__)
    if is_typeddict(annotation):
        return (
            type(value) is dict
            and annotation.__required_keys__ <= value.keys()
            and value.keys() <= annotation.__annotations__.keys()
            and all(
                _matches_wire_type(item, annotation.__annotations__[key])
                for key, item in value.items()
            )
        )
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is NotRequired:
        return _matches_wire_type(value, args[0])
    if origin in (UnionType, Union):
        return any(_matches_wire_type(value, member) for member in args)
    if origin is list:
        return type(value) is list and all(
            _matches_wire_type(item, args[0]) for item in value
        )
    if origin is dict:
        return type(value) is dict and all(
            _matches_wire_type(key, args[0]) and _matches_wire_type(item, args[1])
            for key, item in value.items()
        )
    return type(value) is annotation


def _assert_wire_report(report, *, device: bool) -> None:
    """Pin fixed key order separately from recursive declared value types."""
    from custom_components.laundry_monitor.diagnostic_schema import DiagnosticsReport

    assert _matches_wire_type(report, DiagnosticsReport)
    for path, keys in _REPORT_KEYS.items():
        section = report
        for key in path:
            section = section[key]
        if path == ("storage_snapshot",) and section is None:
            continue
        expected = keys.split()
        if not path and device:
            expected.append("device")
        assert list(section) == expected, path
    for source in report["sources"].values():
        assert list(source) == _SOURCE_REPORT_KEYS.split()
    if device:
        assert list(report["device"]) == [
            "name",
            "name_by_user",
            "manufacturer",
            "model",
        ]


@pytest.mark.parametrize(
    ("case", "power_state", "power_unit", "usable", "entity_available"),
    [
        ("idle_zero", "0", "W", True, True),
        ("idle_missing", None, "W", False, False),
        ("idle_unavailable", "unavailable", "W", False, False),
        ("idle_bad_unit", "45", "V", False, True),
        ("idle_private", "private_reading", "private_unit", False, True),
        ("active", "0.12", "kW", True, True),
        ("restored_detected", "0.12", "kW", True, True),
        ("restored_not_seen", "0.12", "kW", True, True),
        ("expired", "0", "W", True, True),
    ],
)
async def test_end_to_end_diagnostics_contract(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    power_state: str | None,
    power_unit: str,
    usable: bool,
    entity_available: bool,
) -> None:
    """Exercise real HA setup, source validity, active evidence and recovery."""
    active = case == "active"
    restored = case.startswith("restored_")
    expired = case == "expired"
    detected = case == "restored_detected"
    full = active or restored or expired
    running = active or restored
    power_id = "sensor.private_contract_power"
    current_id = "sensor.private_contract_current"
    energy_id = "sensor.private_contract_energy"
    title = "private_contract_title"
    now = dt_util.utcnow()
    started = now - timedelta(days=2) if expired else now - timedelta(minutes=20)
    heating_at = started + timedelta(minutes=4) if detected else None

    if power_state is not None:
        hass.states.async_set(
            power_id,
            power_state,
            {ATTR_UNIT_OF_MEASUREMENT: power_unit, "friendly_name": title},
        )
    data = {
        CONF_NAME: title,
        CONF_POWER_SENSOR: power_id,
        CONF_TRACK_LAUNDRY: True,
        "future_private_config": {"private_token": "private_value"},
    }
    options = {
        CONF_HEATING_POWER_THRESHOLD: "1000",
        CONF_ELECTRICAL_SPIN_POWER_THRESHOLD: "100",
        CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE: "47",
        CONF_HYBRID_SPIN_ENABLED: True,
        "future_private_option": ["private_value"],
    }
    if full:
        data.update({CONF_CURRENT_SENSOR: current_id, CONF_ENERGY_SENSOR: energy_id})
        options[CONF_ELECTRICAL_SPIN_CURRENT_THRESHOLD] = "0.4"
        hass.states.async_set(current_id, "500", {ATTR_UNIT_OF_MEASUREMENT: "mA"})
        hass.states.async_set(energy_id, "12", {ATTR_UNIT_OF_MEASUREMENT: "kWh"})
    elif case == "idle_bad_unit":
        # A configured missing plug and unusable optional current are distinct
        # from unconfigured roles; neither enters the required-source list.
        data.update(
            {
                CONF_CURRENT_SENSOR: current_id,
                CONF_PLUG_SWITCH: "switch.private_contract_missing",
            }
        )
        hass.states.async_set(current_id, "0.5", {ATTR_UNIT_OF_MEASUREMENT: "V"})

    entry = MockConfigEntry(domain=DOMAIN, title=title, data=data, options=options)
    if restored or expired:
        snapshot = RuntimeSnapshot(
            cycle_state=LaundryCycleState.RUNNING,
            last_transition_reason=REASON_POWER_ABOVE_START_THRESHOLD,
            last_state_change=started,
            cycle_started_at=started,
            laundry_present=True,
            cycle_energy_start=11.5,
            cycle_energy_unit="kWh",
            last_cycle_duration=1900.0,
            last_cycle_energy=0.0,
            last_cycle_energy_unit="kWh",
            heating_detected=detected,
            heating_detected_at=heating_at,
            heating_not_seen=not detected,
            heating_detector_version=1,
            heating_power_threshold_w=1000.0,
            heating_confirmation_seconds=30,
            heating_observation_seconds=300,
            heating_max_source_age_seconds=47,
        )
        await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_save(
            {entry.entry_id: snapshot.as_storage_dict()}
        )

    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    export_now = dt_util.utcnow()
    if active:
        # Start a real runtime cycle and send fresh HA source reports.
        with monkeypatch.context() as clock:
            clock.setattr(dt_util, "utcnow", lambda: export_now)
            assert runtime.async_set_cycle_state(
                LaundryCycleState.RUNNING, REASON_POWER_ABOVE_START_THRESHOLD
            )
            hass.states.async_set(power_id, "0.12", {ATTR_UNIT_OF_MEASUREMENT: "kW"})
            hass.states.async_set(
                current_id, "500", {ATTR_UNIT_OF_MEASUREMENT: "mA", "sequence": 1}
            )
            await hass.async_block_till_done()
            started = runtime.cycle_started_at
        assert started is not None
        export_now = started + timedelta(seconds=25)
        runtime._async_cycle_statistics_tick(export_now)
        await hass.async_block_till_done()

    registry = dr.async_get(hass)
    if hasattr(registry, "async_get_device_by_identifier"):
        device = registry.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
    else:
        device = registry.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert device is not None
    device = registry.async_update_device(device.id, name_by_user=title)
    await hass.async_block_till_done()
    before = await runtime.state_store.async_get(entry.entry_id)
    original_config = deepcopy((dict(entry.data), dict(entry.options)))
    emitted: list[str] = []
    for event_name in (
        EVENT_CYCLE_STARTED,
        EVENT_FINAL_SPIN_DETECTED,
        EVENT_CYCLE_FINISHED,
        EVENT_MACHINE_UNLOADED,
        EVENT_STATE_CHANGED,
    ):
        hass.bus.async_listen(
            event_name, lambda event: emitted.append(event.event_type)
        )

    # Freeze elapsed-time reads only while exporting; don't mock the builder,
    # storage read or detector values. Decode JSON to check wire types.
    with monkeypatch.context() as clock:
        clock.setattr(dt_util, "utcnow", lambda: export_now)
        entry_json = json.dumps(
            await async_get_config_entry_diagnostics(hass, entry), allow_nan=False
        )
        device_json = json.dumps(
            await async_get_device_diagnostics(hass, entry, device), allow_nan=False
        )
    report = json.loads(entry_json)
    device_report = json.loads(device_json)
    _assert_wire_report(report, device=False)
    _assert_wire_report(device_report, device=True)
    metadata = device_report.pop("device")
    assert metadata == {
        "name": REDACTED,
        "name_by_user": REDACTED,
        "manufacturer": "Laundry Monitor",
        "model": "Washing Machine Monitor",
    }
    assert json.dumps(device_report, allow_nan=False) == entry_json
    for secret in ("private_", entry.entry_id, device.id):
        assert secret not in entry_json
        assert secret not in device_json

    config = report["config_entry"]
    assert config["title"] == REDACTED
    assert config["version"] == entry.version
    assert config["minor_version"] == entry.minor_version
    expected_data = {
        CONF_NAME: REDACTED,
        CONF_POWER_SENSOR: "sensor.source_1",
        CONF_TRACK_LAUNDRY: True,
    }
    if full:
        expected_data.update(
            {
                CONF_CURRENT_SENSOR: "sensor.source_2",
                CONF_ENERGY_SENSOR: "sensor.source_3",
            }
        )
    elif case == "idle_bad_unit":
        expected_data.update(
            {
                CONF_CURRENT_SENSOR: "sensor.source_2",
                CONF_PLUG_SWITCH: "switch.source_3",
            }
        )
    assert config["data"] == expected_data
    expected_options = {
        key: value for key, value in options.items() if key != "future_private_option"
    }
    assert config["options"] == expected_options
    for key, value in expected_options.items():
        assert type(config["options"][key]) is type(value), key
    assert report["required_sources_unavailable"] == (
        [] if usable else [CONF_POWER_SENSOR]
    )
    source = report["sources"][CONF_POWER_SENSOR]
    state = hass.states.get(power_id)
    assert source == {
        "configured": True,
        "required": True,
        "entity_id": "sensor.source_1",
        "available": usable,
        "entity_available": entity_available,
        "state": REDACTED if case == "idle_private" else power_state,
        "last_changed": state.last_changed.isoformat() if state else None,
        "last_updated": state.last_updated.isoformat() if state else None,
        "attributes": (
            {}
            if state is None
            else {
                "unit_of_measurement": (
                    REDACTED if case == "idle_private" else power_unit
                )
            }
        ),
    }
    for role, details in report["sources"].items():
        if role not in expected_data:
            assert details == {
                "configured": False,
                "required": False,
                "entity_id": None,
                "available": False,
                "entity_available": False,
                "state": None,
                "last_changed": None,
                "last_updated": None,
                "attributes": {},
            }
        else:
            assert details["entity_id"] == expected_data[role]
    if full:
        for role, entity, raw, unit in (
            (CONF_CURRENT_SENSOR, current_id, "500", "mA"),
            (CONF_ENERGY_SENSOR, energy_id, "12", "kWh"),
        ):
            state = hass.states.get(entity)
            assert state is not None
            assert report["sources"][role] == {
                "configured": True,
                "required": False,
                "entity_id": expected_data[role],
                "available": True,
                "entity_available": True,
                "state": raw,
                "last_changed": state.last_changed.isoformat(),
                "last_updated": state.last_updated.isoformat(),
                "attributes": {"unit_of_measurement": unit},
            }
    if case == "idle_bad_unit":
        current = report["sources"][CONF_CURRENT_SENSOR]
        assert current["available"] is False
        assert current["entity_available"] is True
        assert current["state"] == "0.5"
        plug = report["sources"][CONF_PLUG_SWITCH]
        assert plug["configured"] is True
        assert plug["available"] is plug["entity_available"] is False
        assert plug["state"] is plug["last_updated"] is None

    # Negative controls for recursive typing: a bool is not an integer and
    # a nullable field is still required. Test copies only, never live state.
    from custom_components.laundry_monitor.diagnostic_schema import DiagnosticsReport

    invalid = deepcopy(report)
    invalid["runtime"]["rejected_transition_count"] = False
    assert not _matches_wire_type(invalid, DiagnosticsReport)
    invalid = deepcopy(report)
    del invalid["runtime"]["last_rejected_transition"]
    assert not _matches_wire_type(invalid, DiagnosticsReport)

    actual = report["runtime"]
    assert actual["cycle_state"] == actual["state_machine_state"] == (
        "running" if running else "idle"
    )
    reason = (
        REASON_POWER_ABOVE_START_THRESHOLD
        if active
        else REASON_STATE_RESTORED
        if restored
        else REASON_STATE_RECOVERY_FALLBACK
        if expired
        else "initial_setup"
    )
    assert actual["last_transition_reason"] == reason
    assert actual["last_state_change"] == runtime.last_state_change.isoformat()
    if running:
        assert actual["last_state_change"] == started.isoformat()
    assert actual["cycle_started_at"] == (started.isoformat() if running else None)
    assert actual["laundry_present"] is (running or expired)
    assert actual["tracking_enabled"] is True
    assert actual["power"] == (120.0 if running else 0.0 if usable else None)
    assert actual["current"] == (0.5 if full else None)
    assert actual["energy"] == (12.0 if full else None)
    assert actual["energy_unit"] == ("kWh" if full else None)
    assert actual["door_open"] is actual["vibration_active"] is None
    assert actual["leak_detected"] is False
    assert actual["rejected_transition_count"] == 0
    assert actual["last_rejected_transition"] is None
    assert actual["last_unloaded_at"] is None

    statistics = actual["statistics"]
    assert statistics == {
        "current_cycle_duration": (
            round((export_now - started).total_seconds(), 1) if running else None
        ),
        "last_cycle_duration": 1900.0 if restored or expired else None,
        "cycle_energy_start": 12.0 if active else 11.5 if restored else None,
        "cycle_energy_unit": "kWh" if running else None,
        "last_cycle_energy": 0.0 if restored or expired else None,
        "last_cycle_energy_unit": "kWh" if restored or expired else None,
        "final_spin_detected": False,
    }
    detectors = report["detectors"]
    activity = detectors["activity"]
    assert activity["start_threshold"] == 10.0
    assert activity["activity_threshold"] == 5.0
    assert activity["start_confirmation_seconds"] == 30
    assert activity["current_activity_threshold"] == (
        0.1 if CONF_CURRENT_SENSOR in data else None
    )
    assert activity["start_candidate"] is running
    assert activity["power_activity_detected"] is running
    assert activity["current_activity_detected"] is (True if full else None)
    assert activity["activity_detected"] is (running or full)
    assert activity["active_sources"] == (
        ["power", "current"] if running else ["current"] if full else []
    )
    for key, present in (
        ("last_activity", running or full),
        ("last_power_activity", running),
        ("last_current_activity", full),
    ):
        if present:
            assert activity[key] is not None
            assert dt_util.parse_datetime(activity[key]) is not None
        else:
            assert activity[key] is None
    spin = detectors["spin"]
    assert spin["required_events"] == 3
    assert spin["window_seconds"] == 180
    assert spin["min_cycle_seconds"] == 600
    assert spin["activity_max_age_seconds"] == 120
    assert spin["confidence"] == 0.0
    assert spin["evidence_count"] == 0
    assert spin["latest_vibration_evidence_at"] is None
    assert spin["confirmation_path"] is None
    assert spin["gate_reason"] == ("vibration_not_configured" if active else None)
    assert spin["hybrid"] == {
        "enabled": True,
        "required_events": 2,
        "variant": None,
        "effective_min_cycle_seconds": (
            900 if detected else 600 if restored else None
        ),
    }
    heating = spin["heating"]
    assert heating == {
        "state": "detected" if detected else "not_seen" if restored else "unknown",
        "active": False,
        "detected_at": heating_at.isoformat() if detected else None,
        "power_threshold_w": 1000.0,
        "confirmation_seconds": 30,
        "observation_seconds": 300,
        "heated_cycle_min_seconds": 900,
        "max_source_age_seconds": 47,
        "observation_coverage_seconds": (
            25.0 if active else 300.0 if restored and not detected else 0.0
        ),
        "confirmation_coverage_seconds": 0.0,
        "power_source_fresh": active,
    }
    electrical = spin["electrical_candidate"]
    assert electrical == {
        "experimental": True,
        "candidate": active,
        "candidate_since": export_now.isoformat() if active else None,
        "candidate_age_seconds": 0.0 if active else None,
        "heated_min_duration_seconds": 45,
        "window_seconds": 30,
        "min_coverage_seconds": 20,
        "max_source_age_seconds": 47,
        "power_threshold_w": 100.0,
        "current_threshold_a": 0.4 if full else None,
        "power_rolling_median": 120.0 if active else None,
        "current_rolling_median": 0.5 if active else None,
        "current_corroborated": True if active else None,
        "power_source_fresh": active,
        "current_source_fresh": active,
        "power_coverage_seconds": 25.0 if active else 0.0,
        "current_coverage_seconds": 25.0 if active else 0.0,
    }
    assert detectors["finish"] == {
        "confirmation_seconds": 180,
        "final_spin_confirmation_seconds": 180,
        "running_fallback_confirmation_seconds": 600,
        "quiet_since": None,
        "deadline": None,
        "remaining_seconds": None,
    }
    assert detectors["lifecycle"] == {
        "arming_timeout_seconds": 1800,
        "finished_retention_seconds": 300,
        "power_unavailable_grace_seconds": 120,
        "snapshot_max_age_seconds": 86400,
    }

    saved = report["storage_snapshot"]
    if not full:
        assert saved is None
    else:
        expected_snapshot = {
            "cycle_state": "running" if running else "idle",
            # A restored, compatible snapshot retains its stored reason;
            # the runtime independently reports state_restored.
            "last_transition_reason": (
                REASON_STATE_RECOVERY_FALLBACK
                if expired
                else REASON_POWER_ABOVE_START_THRESHOLD
            ),
            "last_state_change": (
                actual["last_state_change"] if expired else started.isoformat()
            ),
            "cycle_started_at": started.isoformat() if running else None,
            "last_unloaded_at": None,
            "heating_detected_at": heating_at.isoformat() if detected else None,
            "laundry_present": True,
            "final_spin_detected": False,
            "heating_detected": detected,
            "heating_not_seen": restored and not detected,
            "cycle_energy_start": 12.0 if active else 11.5 if restored else None,
            "last_cycle_duration": 1900.0 if restored or expired else None,
            "last_cycle_energy": 0.0 if restored or expired else None,
            "heating_detector_version": 1,
            "heating_power_threshold_w": 1000.0,
            "heating_confirmation_seconds": 30,
            "heating_observation_seconds": 300,
            "heating_max_source_age_seconds": 47,
            "cycle_energy_unit": "kWh" if running else None,
            "last_cycle_energy_unit": "kWh" if restored or expired else None,
            "spin_evidence_timestamps": [],
        }
        assert saved == expected_snapshot
        for key, value in expected_snapshot.items():
            assert type(saved[key]) is type(value), key

    await hass.async_block_till_done()
    assert emitted == []
    assert (dict(entry.data), dict(entry.options)) == original_config
    assert await runtime.state_store.async_get(entry.entry_id) == before
