"""Typed, lazy access to existing Laundry Monitor config-entry options."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import const as c


@dataclass(frozen=True, slots=True)
class LaundryOptions:
    """Read effective runtime values without mutating or normalizing saved mappings.

    Conversion is lazy to preserve the original constructor/property timing.
    Raw Home Assistant mappings can contain legacy values; the existing
    conversions and missing-key behavior are intentional.
    """

    _values: Mapping[str, Any]
    _data: Mapping[str, Any]

    @property
    def start_threshold(self) -> float:
        """Return the effective start threshold."""
        return float(
            self._values.get(
                c.CONF_START_THRESHOLD,
                c.DEFAULT_START_THRESHOLD,
            )
        )

    @property
    def activity_threshold(self) -> float:
        """Return the effective activity threshold."""
        return float(
            self._values.get(
                c.CONF_ACTIVITY_THRESHOLD,
                c.DEFAULT_ACTIVITY_THRESHOLD,
            )
        )

    @property
    def current_activity_threshold(self) -> float | None:
        """Return the effective current activity threshold."""
        if not self._data.get(c.CONF_CURRENT_SENSOR):
            return None
        return float(
            self._values.get(
                c.CONF_CURRENT_ACTIVITY_THRESHOLD,
                c.DEFAULT_CURRENT_ACTIVITY_THRESHOLD,
            )
        )

    @property
    def spin_required_events(self) -> int:
        """Return the effective spin required events."""
        return int(
            self._values.get(
                c.CONF_SPIN_REQUIRED_EVENTS,
                c.DEFAULT_SPIN_REQUIRED_EVENTS,
            )
        )

    @property
    def spin_window(self) -> int:
        """Return the effective spin window."""
        return int(self._values.get(c.CONF_SPIN_WINDOW, c.DEFAULT_SPIN_WINDOW))

    @property
    def spin_min_cycle_time(self) -> int:
        """Return the effective spin min cycle time."""
        return int(
            self._values.get(
                c.CONF_SPIN_MIN_CYCLE_TIME,
                c.DEFAULT_SPIN_MIN_CYCLE_TIME,
            )
        )

    @property
    def spin_activity_max_age(self) -> int:
        """Return the effective spin activity max age."""
        return int(
            self._values.get(
                c.CONF_SPIN_ACTIVITY_MAX_AGE,
                c.DEFAULT_SPIN_ACTIVITY_MAX_AGE,
            )
        )

    @property
    def electrical_spin_window(self) -> int:
        """Return the effective electrical spin window."""
        return int(
            self._values.get(
                c.CONF_ELECTRICAL_SPIN_WINDOW,
                c.DEFAULT_ELECTRICAL_SPIN_WINDOW,
            )
        )

    @property
    def electrical_spin_min_coverage(self) -> int:
        """Return the effective electrical spin min coverage."""
        return int(
            self._values.get(
                c.CONF_ELECTRICAL_SPIN_MIN_COVERAGE,
                c.DEFAULT_ELECTRICAL_SPIN_MIN_COVERAGE,
            )
        )

    @property
    def electrical_spin_max_source_age(self) -> int:
        """Return the effective electrical spin max source age."""
        return int(
            self._values.get(
                c.CONF_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
                c.DEFAULT_ELECTRICAL_SPIN_MAX_SOURCE_AGE,
            )
        )

    @property
    def heating_confirmation(self) -> int:
        """Return the effective heating confirmation."""
        return int(
            self._values.get(
                c.CONF_HEATING_CONFIRMATION,
                c.DEFAULT_HEATING_CONFIRMATION,
            )
        )

    @property
    def heating_observation(self) -> int:
        """Return the effective heating observation."""
        return int(
            self._values.get(
                c.CONF_HEATING_OBSERVATION,
                c.DEFAULT_HEATING_OBSERVATION,
            )
        )

    @property
    def finish_confirmation(self) -> int:
        """Return the effective finish confirmation."""
        return int(
            self._values.get(
                c.CONF_FINISH_CONFIRMATION,
                c.DEFAULT_FINISH_CONFIRMATION,
            )
        )

    @property
    def running_finish_confirmation(self) -> int:
        """Return the effective running finish confirmation."""
        return int(
            self._values.get(
                c.CONF_RUNNING_FINISH_CONFIRMATION,
                c.DEFAULT_RUNNING_FINISH_CONFIRMATION,
            )
        )

    @property
    def start_confirmation(self) -> int:
        """Return the effective start confirmation."""
        return int(
            self._values.get(
                c.CONF_START_CONFIRMATION,
                c.DEFAULT_START_CONFIRMATION,
            )
        )

    @property
    def arming_timeout(self) -> int:
        """Return the effective arming timeout."""
        return int(self._values.get(c.CONF_ARMING_TIMEOUT, c.DEFAULT_ARMING_TIMEOUT))

    @property
    def finished_retention(self) -> int:
        """Return the effective finished retention."""
        return int(
            self._values.get(
                c.CONF_FINISHED_RETENTION,
                c.DEFAULT_FINISHED_RETENTION,
            )
        )

    @property
    def power_unavailable_grace(self) -> int:
        """Return the effective power unavailable grace."""
        return int(
            self._values.get(
                c.CONF_POWER_UNAVAILABLE_GRACE,
                c.DEFAULT_POWER_UNAVAILABLE_GRACE,
            )
        )

    @property
    def snapshot_max_age(self) -> int:
        """Return the effective snapshot max age."""
        return int(
            self._values.get(
                c.CONF_SNAPSHOT_MAX_AGE,
                c.DEFAULT_SNAPSHOT_MAX_AGE,
            )
        )

    @property
    def hybrid_spin_enabled(self) -> bool:
        """Return the effective hybrid spin enabled."""
        return bool(
            self._values.get(
                c.CONF_HYBRID_SPIN_ENABLED,
                c.DEFAULT_HYBRID_SPIN_ENABLED,
            )
        )

    @property
    def hybrid_spin_required_events(self) -> int:
        """Return the effective hybrid spin required events."""
        return int(
            self._values.get(
                c.CONF_HYBRID_SPIN_REQUIRED_EVENTS,
                c.DEFAULT_HYBRID_SPIN_REQUIRED_EVENTS,
            )
        )

    @property
    def heated_cycle_min_time(self) -> int:
        """Return the effective heated cycle min time."""
        return int(
            self._values.get(
                c.CONF_HEATED_CYCLE_MIN_TIME,
                c.DEFAULT_HEATED_CYCLE_MIN_TIME,
            )
        )

    @property
    def electrical_spin_power_threshold(self) -> float | None:
        """Return the optional electrical spin power threshold."""
        if c.CONF_ELECTRICAL_SPIN_POWER_THRESHOLD not in self._values:
            return None
        return float(self._values[c.CONF_ELECTRICAL_SPIN_POWER_THRESHOLD])

    @property
    def electrical_spin_current_threshold(self) -> float | None:
        """Return the optional electrical spin current threshold."""
        if not self._data.get(c.CONF_CURRENT_SENSOR):
            return None
        if c.CONF_ELECTRICAL_SPIN_CURRENT_THRESHOLD not in self._values:
            return None
        return float(self._values[c.CONF_ELECTRICAL_SPIN_CURRENT_THRESHOLD])

    @property
    def heating_power_threshold(self) -> float | None:
        """Return the optional heating power threshold."""
        if c.CONF_HEATING_POWER_THRESHOLD not in self._values:
            return None
        return float(self._values[c.CONF_HEATING_POWER_THRESHOLD])
