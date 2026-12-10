"""Characterize the typed runtime option boundary."""

from __future__ import annotations

import pytest

from custom_components.laundry_monitor.options import LaundryOptions


@pytest.mark.parametrize(
    ("key", "default", "raw", "expected"),
    [
        ("start_threshold", 10.0, "7.5", 7.5),
        ("activity_threshold", 5.0, "4.5", 4.5),
        ("current_activity_threshold", 0.1, "0.2", 0.2),
        ("spin_required_events", 3, 4.9, 4),
        ("spin_window", 180, "240", 240),
        ("spin_min_cycle_time", 600, 0, 0),
        ("spin_activity_max_age", 120, 150, 150),
        ("electrical_spin_window", 30, 40, 40),
        ("electrical_spin_min_coverage", 20, 25, 25),
        ("electrical_spin_max_source_age", 30, 47, 47),
        ("heating_confirmation", 30, 40, 40),
        ("heating_observation", 300, 360, 360),
        ("finish_confirmation", 180, 179, 179),
        ("running_finish_confirmation", 600, 900, 900),
        ("start_confirmation", 30, 0, 0),
        ("arming_timeout", 1800, 0, 0),
        ("finished_retention", 300, 0, 0),
        ("power_unavailable_grace", 120, 0, 0),
        ("snapshot_max_age", 86400, 43200, 43200),
        ("hybrid_spin_enabled", False, 1, True),
        ("hybrid_spin_required_events", 2, 3, 3),
        ("heated_cycle_min_time", 900, 1200, 1200),
        ("electrical_spin_power_threshold", None, "119.9", 119.9),
        ("electrical_spin_current_threshold", None, "0.7", 0.7),
        ("heating_power_threshold", None, 1000, 1000.0),
    ],
)
def test_effective_values(key, default, raw, expected) -> None:
    """Missing and present values retain their conversions and exact types."""
    values = {}
    data = {"current_sensor": "sensor.current"}
    options = LaundryOptions(values, data)
    actual = getattr(options, key)
    assert actual == default
    assert type(actual) is type(default)

    values[key] = raw
    actual = getattr(options, key)
    assert actual == expected
    assert type(actual) is type(expected)
    assert values == {key: raw}
    assert data == {"current_sensor": "sensor.current"}


@pytest.mark.parametrize(
    "source", [{}, {"current_sensor": ""}, {"current_sensor": None}]
)
def test_unconfigured_current_ignores_saved_values(source) -> None:
    """Absent current sources do not read even malformed current settings."""
    values = {
        "current_activity_threshold": None,
        "electrical_spin_current_threshold": "invalid",
    }
    options = LaundryOptions(values, source)
    assert options.current_activity_threshold is None
    assert options.electrical_spin_current_threshold is None


def test_present_invalid_value_is_not_treated_as_missing() -> None:
    """Keep legacy exception behavior and avoid eager conversion."""
    options = LaundryOptions(
        {"electrical_spin_power_threshold": None, "arming_timeout": "invalid"},
        {},
    )
    assert options.start_threshold == 10.0
    with pytest.raises(TypeError):
        _ = options.electrical_spin_power_threshold
    with pytest.raises(ValueError):
        _ = options.arming_timeout
