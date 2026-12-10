"""Characterize the sanitized diagnostics projection boundary."""

from copy import deepcopy

import pytest

from custom_components.laundry_monitor.diagnostic_privacy import (
    REDACTED,
    SourceAliases,
    safe_device_metadata,
    safe_snapshot,
    safe_source_attributes,
    safe_unit,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("W", "W"),
        ("A", "A"),
        ("kWh", "kWh"),
        ("kw", "kw"),
        ("V", "V"),
        ("private_unit", REDACTED),
        ({"private": "unit"}, REDACTED),
    ],
)
def test_unit_projection_contract(raw, expected) -> None:
    """Keep the original bounded vocabulary and absent-label semantics."""
    assert safe_unit(raw) == expected
    assert type(safe_unit(raw)) is type(expected)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({}, {}),
        (
            {
                "device_class": "power",
                "state_class": "measurement",
                "unit_of_measurement": "W",
                "friendly_name": "private_name",
            },
            {
                "device_class": "power",
                "state_class": "measurement",
                "unit_of_measurement": "W",
            },
        ),
        (
            {"device_class": None, "state_class": None, "unit_of_measurement": None},
            {"device_class": None, "state_class": None, "unit_of_measurement": None},
        ),
        (
            {
                "device_class": ["private"],
                "state_class": "private",
                "unit_of_measurement": 1,
                "future": {"private": "token"},
            },
            {
                "device_class": REDACTED,
                "state_class": REDACTED,
                "unit_of_measurement": REDACTED,
            },
        ),
    ],
)
def test_source_attribute_projection_contract(raw, expected) -> None:
    """Only present technical keys leave the source attribute projection."""
    original = deepcopy(raw)
    actual = safe_source_attributes(raw)
    assert actual == expected
    assert list(actual) == list(expected)
    assert raw == original


@pytest.mark.parametrize(
    ("flag", "number", "expected_flag", "expected_number"),
    [
        (True, 0, True, 0),
        (False, 1.25, False, 1.25),
        (None, "+1.25e2", None, "+1.25e2"),
        ("true", True, REDACTED, REDACTED),
        (1, float("inf"), REDACTED, REDACTED),
        ({"private": "flag"}, ["private"], REDACTED, REDACTED),
    ],
)
def test_config_projection_contract(
    flag, number, expected_flag, expected_number
) -> None:
    """Preserve raw scalar types, presence, alias identity and redaction."""
    raw = {
        "power_sensor": "sensor.source_1",
        "current_sensor": "sensor.source_1",
        "name": "private_name",
        "track_laundry": flag,
        "start_threshold": number,
        "future": {"private": "token"},
    }
    original = deepcopy(raw)
    aliases = SourceAliases(raw)
    actual = aliases.project(raw)
    expected = {
        "power_sensor": "sensor.source_2",
        "current_sensor": "sensor.source_2",
        "name": REDACTED,
        "track_laundry": expected_flag,
        "start_threshold": expected_number,
    }
    assert actual == expected
    assert list(actual) == list(expected)
    for key, value in expected.items():
        assert type(actual[key]) is type(value)
    assert raw == original


@pytest.mark.parametrize(
    ("timestamps", "expected_timestamps"),
    [
        ([], []),
        (
            ["2026-01-01T10:00:00Z", None, "private_timestamp"],
            ["2026-01-01T10:00:00+00:00", None, REDACTED],
        ),
        (("2026-01-01T10:00:00", 123), [REDACTED, REDACTED]),
        ({"private": "token"}, REDACTED),
    ],
)
def test_snapshot_projection_contract(timestamps, expected_timestamps) -> None:
    """Keep the fixed field set, heterogeneous scalars and safe list values."""
    raw = {
        "cycle_state": "running",
        "last_transition_reason": "private_reason",
        "laundry_present": True,
        "heating_not_seen": False,
        "last_cycle_duration": 0.0,
        "heating_detector_version": 1,
        "heating_power_threshold_w": "1000",
        "heating_max_source_age_seconds": True,
        "last_state_change": "2026-01-01T10:00:00Z",
        "cycle_energy_unit": "kWh",
        "spin_evidence_timestamps": timestamps,
        "future": {"private": "token"},
    }
    original = deepcopy(raw)
    expected = {
        "cycle_state": "running",
        "last_transition_reason": REDACTED,
        "last_state_change": "2026-01-01T10:00:00+00:00",
        "cycle_started_at": None,
        "last_unloaded_at": None,
        "heating_detected_at": None,
        "laundry_present": True,
        "final_spin_detected": None,
        "heating_detected": None,
        "heating_not_seen": False,
        "cycle_energy_start": None,
        "last_cycle_duration": 0.0,
        "last_cycle_energy": None,
        "heating_detector_version": 1,
        "heating_power_threshold_w": "1000",
        "heating_confirmation_seconds": None,
        "heating_observation_seconds": None,
        "heating_max_source_age_seconds": REDACTED,
        "cycle_energy_unit": "kWh",
        "last_cycle_energy_unit": None,
        "spin_evidence_timestamps": expected_timestamps,
    }
    actual = safe_snapshot(raw)
    assert actual == expected
    assert list(actual) == list(expected)
    for key, value in expected.items():
        assert type(actual[key]) is type(value)
    assert raw == original


def test_device_projection_contract() -> None:
    """Registry overrides cannot expand the fixed product vocabulary."""
    assert safe_device_metadata(
        name="private_name",
        name_by_user=None,
        manufacturer="Laundry Monitor",
        model="private_model",
    ) == {
        "name": REDACTED,
        "name_by_user": None,
        "manufacturer": "Laundry Monitor",
        "model": REDACTED,
    }


def test_multiple_reserved_aliases_across_mappings() -> None:
    """Skip every reserved identifier, including fallback-domain aliases."""
    data = {
        "door_sensor": "custom.private_door",
        "current_sensor": "sensor.source_2",
        "power_sensor": "sensor.source_1",
    }
    options = {
        "energy_sensor": "source.source_6",
        "power_sensor": "sensor.source_1",
        "current_sensor": "sensor.source_3",
    }
    original = deepcopy((data, options))
    aliases = SourceAliases(data, options)
    public = aliases.project(data)
    other = aliases.project(options)
    assert public == {
        "power_sensor": "sensor.source_4",
        "current_sensor": "sensor.source_5",
        "door_sensor": "source.source_7",
    }
    assert other == {
        "power_sensor": "sensor.source_4",
        "current_sensor": "sensor.source_8",
        "energy_sensor": "source.source_9",
    }
    reserved = set(data.values()) | set(options.values())
    exported = set(public.values()) | set(other.values())
    assert len(exported) == 5
    assert exported.isdisjoint(reserved)
    assert (data, options) == original
