"""Diagnostics support for Laundry Monitor."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr

from .const import (
    CONF_CURRENT_SENSOR,
    CONF_DOOR_SENSOR,
    CONF_ENERGY_SENSOR,
    CONF_LEAK_SENSOR,
    CONF_PLUG_SWITCH,
    CONF_POWER_SENSOR,
    CONF_VIBRATION_SENSOR,
)
from .diagnostic_privacy import (
    SourceAliases,
    private_label,
    safe_device_metadata,
    safe_reason,
    safe_rejected_transition,
    safe_snapshot,
    safe_source_attributes,
    safe_source_state,
    safe_unit,
)
from .runtime import LaundryMonitorRuntime
from .source_units import normalized_current, normalized_power, state_as_float

type LaundryMonitorConfigEntry = ConfigEntry[LaundryMonitorRuntime]

_SOURCE_DEFINITIONS: tuple[tuple[str, bool, bool], ...] = (
    (CONF_POWER_SENSOR, True, True),
    (CONF_CURRENT_SENSOR, False, True),
    (CONF_DOOR_SENSOR, False, False),
    (CONF_VIBRATION_SENSOR, False, False),
    (CONF_LEAK_SENSOR, False, False),
    (CONF_ENERGY_SENSOR, False, True),
    (CONF_PLUG_SWITCH, False, False),
)

def _serialize_datetime(value: datetime | None) -> str | None:
    """Serialize an optional datetime."""
    return value.isoformat() if value is not None else None


def _source_diagnostics(
    hass: HomeAssistant,
    entity_id: str | None,
    *,
    source_key: str,
    public_entity_id: str | None,
    required: bool,
    numeric: bool,
) -> dict[str, Any]:
    """Report HA availability separately from detector-usable measurements."""
    if not entity_id:
        return {
            "configured": False,
            "required": required,
            "entity_id": None,
            "available": False,
            "entity_available": False,
            "state": None,
            "last_changed": None,
            "last_updated": None,
            "attributes": {},
        }

    state: State | None = (
        hass.states.get(entity_id) if isinstance(entity_id, str) else None
    )

    if state is None:
        return {
            "configured": True,
            "required": required,
            "entity_id": public_entity_id,
            "available": False,
            "entity_available": False,
            "state": None,
            "last_changed": None,
            "last_updated": None,
            "attributes": {},
        }

    # A source can exist and report a valid HA state while using an
    # incompatible measurement unit. In that case it is not usable by the
    # runtime, even though HA still considers the entity available.
    entity_available = state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    # Power/current use source-specific unit validation before the generic
    # numeric branch; numeric currently applies only to the energy source.
    if source_key == CONF_POWER_SENSOR:
        usable = normalized_power(state) is not None
    elif source_key == CONF_CURRENT_SENSOR:
        usable = normalized_current(state) is not None
    elif numeric:
        # Energy is independently numeric; do not interpret it as W/A.
        usable = state_as_float(state) is not None
    else:
        usable = entity_available

    return {
        "configured": True,
        "required": required,
        "entity_id": public_entity_id,
        "available": usable,
        "entity_available": entity_available,
        "state": safe_source_state(state.state, numeric=numeric),
        "last_changed": state.last_changed.isoformat(),
        "last_updated": state.last_updated.isoformat(),
        "attributes": safe_source_attributes(state.attributes),
    }


async def _async_build_diagnostics(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
) -> dict[str, Any]:
    """Build diagnostics shared by config-entry and device exports."""
    runtime = entry.runtime_data
    aliases = SourceAliases(entry.data, entry.options)

    sources = {
        source_key: _source_diagnostics(
            hass,
            entry.data.get(source_key),
            source_key=source_key,
            public_entity_id=aliases.get(entry.data.get(source_key)),
            required=required,
            numeric=numeric,
        )
        for source_key, required, numeric in _SOURCE_DEFINITIONS
    }

    snapshot = await runtime.state_store.async_get(entry.entry_id)

    return {
        "config_entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "title": private_label(entry.title),
            "data": aliases.project(entry.data),
            "options": aliases.project(entry.options),
        },
        "sources": sources,
        "required_sources_unavailable": [
            source_key
            for source_key, required, _numeric in _SOURCE_DEFINITIONS
            if required and not sources[source_key]["available"]
        ],
        "runtime": {
            "cycle_state": runtime.cycle_state.value,
            "state_machine_state": runtime.state_machine.state.value,
            "last_transition_reason": safe_reason(runtime.last_transition_reason),
            "last_state_change": _serialize_datetime(
                runtime.last_state_change
            ),
            "cycle_started_at": _serialize_datetime(
                runtime.cycle_started_at
            ),
            "laundry_present": runtime.laundry_present,
            "last_unloaded_at": _serialize_datetime(
                runtime.last_unloaded_at
            ),
            "tracking_enabled": runtime.tracking_enabled,
            "power": runtime.power,
            "current": runtime.current,
            "door_open": runtime.door_open,
            "vibration_active": runtime.vibration_active,
            "leak_detected": runtime.leak_detected,
            "energy": runtime.energy,
            "energy_unit": safe_unit(runtime.energy_unit),
            "rejected_transition_count": (
                runtime.rejected_transition_count
            ),
            "last_rejected_transition": safe_rejected_transition(
                runtime.last_rejected_transition
            ),
            "statistics": {
                "current_cycle_duration": (
                    runtime.current_cycle_duration
                ),
                "last_cycle_duration": runtime.last_cycle_duration,
                "cycle_energy_start": runtime.cycle_energy_start,
                "cycle_energy_unit": safe_unit(runtime.cycle_energy_unit),
                "last_cycle_energy": runtime.last_cycle_energy,
                "last_cycle_energy_unit": safe_unit(
                    runtime.last_cycle_energy_unit
                ),
                "final_spin_detected": runtime.final_spin_detected,
            },
        },
        "detectors": {
            "activity": {
                "start_threshold": (
                    runtime.activity_detector.start_threshold
                ),
                "activity_threshold": (
                    runtime.activity_detector.activity_threshold
                ),
                "current_activity_threshold": (
                    runtime.activity_detector.current_activity_threshold
                ),
                "start_confirmation_seconds": (
                    runtime.start_confirmation_seconds
                ),
                "activity_detected": runtime.activity_detected,
                "power_activity_detected": (
                    runtime.power_activity_detected
                ),
                "current_activity_detected": (
                    runtime.current_activity_detected
                ),
                "active_sources": [
                    source
                    for source, active in (
                        ("power", runtime.power_activity_detected),
                        ("current", runtime.current_activity_detected),
                    )
                    if active is True
                ],
                "start_candidate": (
                    runtime.activity_detector.start_candidate
                ),
                "last_activity": _serialize_datetime(
                    runtime.last_activity
                ),
                "last_power_activity": _serialize_datetime(
                    runtime.last_power_activity
                ),
                "last_current_activity": _serialize_datetime(
                    runtime.last_current_activity
                ),
            },
            "spin": {
                "required_events": (
                    runtime.spin_detector.required_events
                ),
                "window_seconds": (
                    runtime.spin_detector.window_seconds
                ),
                "min_cycle_seconds": (
                    runtime.spin_detector.min_cycle_seconds
                ),
                "activity_max_age_seconds": (
                    runtime.spin_detector.activity_max_age_seconds
                ),
                "confidence": runtime.final_spin_confidence,
                "evidence_count": (
                    runtime.final_spin_evidence_count
                ),
                "latest_vibration_evidence_at": _serialize_datetime(
                    runtime.spin_detector.latest_evidence_at
                ),
                "confirmation_path": runtime.final_spin_confirmation_path,
                "gate_reason": runtime.spin_gate_reason,
                "hybrid": {
                    "enabled": runtime.hybrid_spin_enabled,
                    "required_events": runtime.hybrid_spin_required_events,
                    "variant": runtime.final_spin_hybrid_variant,
                    "effective_min_cycle_seconds": (
                        runtime.effective_hybrid_min_cycle_seconds
                    ),
                },
                "heating": {
                    "state": runtime.heating_state.value,
                    "active": runtime.heating_detector.heating_active,
                    "detected_at": _serialize_datetime(
                        runtime.heating_detector.detected_at
                    ),
                    "power_threshold_w": (
                        runtime.heating_detector.power_threshold_w
                    ),
                    "confirmation_seconds": (
                        runtime.heating_detector.confirmation_seconds
                    ),
                    "observation_seconds": (
                        runtime.heating_detector.observation_seconds
                    ),
                    "heated_cycle_min_seconds": (
                        runtime.heated_cycle_min_seconds
                    ),
                    "max_source_age_seconds": (
                        runtime.heating_detector.max_source_age_seconds
                    ),
                    "observation_coverage_seconds": (
                        runtime.heating_detector.observation_coverage_seconds
                    ),
                    "confirmation_coverage_seconds": (
                        runtime.heating_detector.confirmation_coverage_seconds
                    ),
                    "power_source_fresh": (
                        runtime.heating_detector.power_source_fresh
                    ),
                },
                "electrical_candidate": {
                    "experimental": True,
                    "candidate": runtime.spin_electrical_candidate,
                    "candidate_since": _serialize_datetime(
                        runtime.spin_electrical_candidate_since
                    ),
                    "candidate_age_seconds": (
                        runtime.spin_electrical_candidate_age_seconds
                    ),
                    "heated_min_duration_seconds": (
                        runtime.heated_electrical_candidate_min_duration_seconds
                    ),
                    "window_seconds": (
                        runtime.electrical_spin_detector.window_seconds
                    ),
                    "min_coverage_seconds": (
                        runtime.electrical_spin_detector.min_coverage_seconds
                    ),
                    "max_source_age_seconds": (
                        runtime.electrical_spin_detector.max_source_age_seconds
                    ),
                    "power_threshold_w": (
                        runtime.electrical_spin_detector.power_threshold_w
                    ),
                    "current_threshold_a": (
                        runtime.electrical_spin_detector.current_threshold_a
                    ),
                    "power_rolling_median": (
                        runtime.spin_power_rolling_median
                    ),
                    "current_rolling_median": (
                        runtime.spin_current_rolling_median
                    ),
                    "current_corroborated": (
                        runtime.electrical_spin_detector.current_corroborated
                    ),
                    "power_source_fresh": (
                        runtime.electrical_spin_detector.power_source_fresh
                    ),
                    "current_source_fresh": (
                        runtime.electrical_spin_detector.current_source_fresh
                    ),
                    "power_coverage_seconds": (
                        runtime.electrical_spin_detector.power_coverage_seconds
                    ),
                    "current_coverage_seconds": (
                        runtime.electrical_spin_detector.current_coverage_seconds
                    ),
                },
            },
            "finish": {
                "confirmation_seconds": (
                    runtime.finish_detector.confirmation_seconds
                ),
                "final_spin_confirmation_seconds": (
                    runtime.finish_detector.confirmation_seconds
                ),
                "running_fallback_confirmation_seconds": (
                    runtime.running_finish_detector.confirmation_seconds
                ),
                "quiet_since": _serialize_datetime(
                    runtime.finish_quiet_since
                ),
                "deadline": _serialize_datetime(
                    runtime.finish_deadline
                ),
                "remaining_seconds": (
                    runtime.finish_remaining_seconds
                ),
            },
            "lifecycle": {
                "arming_timeout_seconds": runtime.arming_timeout_seconds,
                "finished_retention_seconds": (
                    runtime.finished_retention_seconds
                ),
                "power_unavailable_grace_seconds": (
                    runtime.power_unavailable_grace_seconds
                ),
                "snapshot_max_age_seconds": (
                    runtime.snapshot_max_age_seconds
                ),
            },
        },
        "storage_snapshot": (
            safe_snapshot(snapshot.as_storage_dict())
            if snapshot is not None
            else None
        ),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a Laundry Monitor config entry."""
    return await _async_build_diagnostics(hass, entry)


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
    device: dr.DeviceEntry,
) -> dict[str, Any]:
    """Return diagnostics for a Laundry Monitor device."""
    diagnostics = await _async_build_diagnostics(hass, entry)
    diagnostics["device"] = safe_device_metadata(
        name=device.name,
        name_by_user=device.name_by_user,
        manufacturer=device.manufacturer,
        model=device.model,
    )
    return diagnostics
