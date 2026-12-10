"""Privacy-preserving projections for downloadable diagnostics only."""

from __future__ import annotations

import re
from collections.abc import Mapping, Set
from datetime import datetime
from math import isfinite
from typing import Any

from homeassistant.const import CONF_NAME
from homeassistant.util.unit_conversion import (
    ElectricCurrentConverter,
    EnergyConverter,
    PowerConverter,
)

from . import const as c

REDACTED = "**REDACTED**"

# Sanitized output types, not types for untrusted input mappings.
type DiagnosticScalar = bool | int | float | str | None
type ConfigProjection = dict[str, DiagnosticScalar]
type SnapshotProjection = dict[str, DiagnosticScalar | list[str | None]]

_SOURCE_KEYS = (
    c.CONF_POWER_SENSOR,
    c.CONF_CURRENT_SENSOR,
    c.CONF_DOOR_SENSOR,
    c.CONF_VIBRATION_SENSOR,
    c.CONF_LEAK_SENSOR,
    c.CONF_ENERGY_SENSOR,
    c.CONF_PLUG_SWITCH,
)
_BOOLEAN_KEYS = (c.CONF_TRACK_LAUNDRY, c.CONF_HYBRID_SPIN_ENABLED)
_NUMBER_KEYS = (
    c.CONF_ACTIVITY_THRESHOLD,
    c.CONF_CURRENT_ACTIVITY_THRESHOLD,
    c.CONF_START_THRESHOLD,
    c.CONF_START_CONFIRMATION,
    c.CONF_SPIN_REQUIRED_EVENTS,
    c.CONF_SPIN_WINDOW,
    c.CONF_SPIN_MIN_CYCLE_TIME,
    c.CONF_SPIN_ACTIVITY_MAX_AGE,
    c.CONF_ELECTRICAL_SPIN_WINDOW,
    c.CONF_ELECTRICAL_SPIN_MIN_COVERAGE,
    c.CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
    c.CONF_ELECTRICAL_SPIN_POWER_THRESHOLD,
    c.CONF_ELECTRICAL_SPIN_CURRENT_THRESHOLD,
    c.CONF_HEATING_POWER_THRESHOLD,
    c.CONF_HEATING_CONFIRMATION,
    c.CONF_HEATING_OBSERVATION,
    c.CONF_HEATED_CYCLE_MIN_TIME,
    c.CONF_HYBRID_SPIN_REQUIRED_EVENTS,
    c.CONF_FINISH_CONFIRMATION,
    c.CONF_RUNNING_FINISH_CONFIRMATION,
    c.CONF_ARMING_TIMEOUT,
    c.CONF_FINISHED_RETENTION,
    c.CONF_POWER_UNAVAILABLE_GRACE,
    c.CONF_SNAPSHOT_MAX_AGE,
)

# Keep known measurement labels (including common incompatible electrical
# units and the documented wrong-case example), not arbitrary source text.
_UNITS = (
    set(PowerConverter.VALID_UNITS)
    | set(ElectricCurrentConverter.VALID_UNITS)
    | set(EnergyConverter.VALID_UNITS)
    | {"V", "mV", "kV", "VA", "kVA", "var", "kvar", "kw", "µA"}
)
_DEVICE_CLASSES = {
    "power",
    "current",
    "energy",
    "door",
    "vibration",
    "moisture",
    "outlet",
    "voltage",
    "apparent_power",
    "reactive_power",
    "switch",
}
_STATE_CLASSES = {"measurement", "total", "total_increasing"}
_REASONS = {
    c.REASON_INITIAL_SETUP,
    c.REASON_DOOR_CLOSED,
    c.REASON_DOOR_OPENED_BEFORE_START,
    c.REASON_ARMING_TIMEOUT,
    c.REASON_POWER_ABOVE_START_THRESHOLD,
    c.REASON_ACTIVITY_RESUMED_AFTER_FINAL_SPIN,
    c.REASON_FINAL_SPIN_CONFIRMED,
    c.REASON_FINISH_INACTIVITY_CONFIRMED,
    c.REASON_FINISH_FALLBACK_CONFIRMED,
    c.REASON_FINISHED_RETENTION_EXPIRED,
    c.REASON_MARKED_UNLOADED,
    c.REASON_POWER_SENSOR_UNAVAILABLE,
    c.REASON_POWER_SENSOR_RECOVERED,
    c.REASON_STATE_RESTORED,
    c.REASON_STATE_RECOVERY_FALLBACK,
}
_STATES = {state.value for state in c.LaundryCycleState}
_NUMERIC_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _allowed(value: Any, allowed: Set[str | None]) -> str | None:
    """Keep only recognized string labels and null."""
    if value is None:
        return None
    return value if isinstance(value, str) and value in allowed else REDACTED


def private_label(value: Any) -> str | None:
    """Hide a free-text name while retaining absence."""
    return None if value is None else REDACTED


def safe_unit(value: Any) -> str | None:
    """Keep diagnostic units from a bounded vocabulary."""
    return _allowed(value, _UNITS)


def safe_reason(value: Any) -> str | None:
    """Keep only integration-owned transition reason codes."""
    return _allowed(value, _REASONS)


def safe_rejected_transition(value: Any) -> str | None:
    """Preserve known transition endpoints without exporting free text."""
    if value is None:
        return None
    if isinstance(value, str):
        endpoints, sep, reason = value.partition(":")
        old, arrow, new = endpoints.partition("->")
        if sep and arrow and old in _STATES and new in _STATES:
            return f"{old}->{new}:{safe_reason(reason)}"
    return REDACTED


def _safe_number(value: Any) -> int | float | str | None:
    """Keep finite numbers or numeric strings; reject nested/free text."""
    if value is None:
        return None
    if type(value) not in (int, float) and not (
        isinstance(value, str) and _NUMERIC_TEXT.fullmatch(value)
    ):
        return REDACTED
    try:
        if isfinite(float(value)):
            return value
    except ValueError, OverflowError:
        pass
    return REDACTED


def _safe_bool(value: Any) -> bool | str | None:
    """Keep real boolean flags, not truthy user-controlled objects."""
    return value if value is None or isinstance(value, bool) else REDACTED


def safe_source_state(value: str, *, numeric: bool) -> str:
    """Keep useful readings and HA state tokens, never arbitrary text."""
    if value in {"unknown", "unavailable"}:
        return value
    if numeric:
        # Even overflow/non-finite numeric reports help explain rejection.
        if _NUMERIC_TEXT.fullmatch(value) or value.lower() in {
            "nan",
            "+nan",
            "-nan",
            "inf",
            "+inf",
            "-inf",
            "infinity",
            "+infinity",
            "-infinity",
        }:
            return value
    elif value in {"on", "off"}:
        return value
    return REDACTED


def safe_source_attributes(attributes: Mapping[str, Any]) -> dict[str, str | None]:
    """Project only known technical attributes and recognized labels."""
    allowed: dict[str, Set[str | None]] = {
        "device_class": _DEVICE_CLASSES,
        "state_class": _STATE_CLASSES,
        "unit_of_measurement": _UNITS,
    }
    return {
        key: _allowed(attributes[key], values)
        for key, values in allowed.items()
        if key in attributes
    }


class SourceAliases:
    """Allocate report-local, non-hashed source aliases by encounter order."""

    def __init__(self, *configs: Mapping[str, Any]) -> None:
        """Reserve actual identifiers, including ones resembling aliases."""
        self._aliases: dict[str, str] = {}
        identifiers = [
            value
            for config in configs
            for key in _SOURCE_KEYS
            if isinstance((value := config.get(key)), str) and value
        ]
        reserved = set(identifiers)
        index = 0
        for identifier in identifiers:
            if identifier in self._aliases:
                continue
            domain = identifier.partition(".")[0]
            if domain not in {"sensor", "binary_sensor", "switch"}:
                domain = "source"
            while True:
                index += 1
                alias = f"{domain}.source_{index}"
                if alias not in reserved:
                    break
            self._aliases[identifier] = alias

    def get(self, value: Any) -> str | None:
        """Return the report-local alias, not a raw identifier."""
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            return REDACTED
        return self._aliases.get(value, REDACTED)

    def project(self, config: Mapping[str, Any]) -> ConfigProjection:
        """Project recognized configuration keys without copying extras."""
        result: ConfigProjection = {
            key: self.get(config[key]) for key in _SOURCE_KEYS if key in config
        }
        if CONF_NAME in config:
            result[CONF_NAME] = private_label(config[CONF_NAME])
        result.update(
            (key, _safe_bool(config[key])) for key in _BOOLEAN_KEYS if key in config
        )
        result.update(
            (key, _safe_number(config[key])) for key in _NUMBER_KEYS if key in config
        )
        return result


def _safe_timestamp(value: Any) -> str | None:
    """Keep ISO timestamps without arbitrary embedded text."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value)
            if timestamp.utcoffset() is not None:
                return timestamp.isoformat()
        except ValueError, OverflowError:
            pass
    return REDACTED


def safe_snapshot(snapshot: Mapping[str, Any]) -> SnapshotProjection:
    """Project the current storage schema, excluding unknown future keys."""
    result: SnapshotProjection = {
        "cycle_state": _allowed(snapshot.get("cycle_state"), _STATES),
        "last_transition_reason": safe_reason(snapshot.get("last_transition_reason")),
    }
    for key in (
        "last_state_change",
        "cycle_started_at",
        "last_unloaded_at",
        "heating_detected_at",
    ):
        result[key] = _safe_timestamp(snapshot.get(key))
    for key in (
        "laundry_present",
        "final_spin_detected",
        "heating_detected",
        "heating_not_seen",
    ):
        result[key] = _safe_bool(snapshot.get(key))
    for key in (
        "cycle_energy_start",
        "last_cycle_duration",
        "last_cycle_energy",
        "heating_detector_version",
        "heating_power_threshold_w",
        "heating_confirmation_seconds",
        "heating_observation_seconds",
        "heating_max_source_age_seconds",
    ):
        result[key] = _safe_number(snapshot.get(key))
    for key in ("cycle_energy_unit", "last_cycle_energy_unit"):
        result[key] = safe_unit(snapshot.get(key))
    timestamps = snapshot.get("spin_evidence_timestamps", [])
    result["spin_evidence_timestamps"] = (
        [_safe_timestamp(value) for value in timestamps]
        if isinstance(timestamps, (list, tuple))
        else REDACTED
    )
    return result


def safe_device_metadata(
    *, name: Any, name_by_user: Any, manufacturer: Any, model: Any
) -> dict[str, str | None]:
    """Keep only fixed product metadata, not registry overrides."""
    return {
        "name": private_label(name),
        "name_by_user": private_label(name_by_user),
        "manufacturer": _allowed(manufacturer, {"Laundry Monitor"}),
        "model": _allowed(model, {"Washing Machine Monitor"}),
    }
