"""Persistent runtime snapshots for Laundry Monitor."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LaundryCycleState

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.runtime"

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SnapshotReadResult:
    """Decoded snapshot and fixed schema field names, never raw values.

    A missing snapshot has neither a value nor invalid fields. A rejected
    snapshot has invalid fields but no value. A partial recovery retains
    a snapshot alongside its invalid fields. Not persisted.
    """

    snapshot: RuntimeSnapshot | None
    invalid_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """Persisted runtime state for one config entry."""

    cycle_state: LaundryCycleState
    last_transition_reason: str
    # None means persisted transition timing is unusable: never resume a state.
    last_state_change: datetime | None
    cycle_started_at: datetime | None
    laundry_present: bool
    last_unloaded_at: datetime | None = None
    cycle_energy_start: float | None = None
    cycle_energy_unit: str | None = None
    last_cycle_duration: float | None = None
    last_cycle_energy: float | None = None
    last_cycle_energy_unit: str | None = None
    final_spin_detected: bool = False
    heating_detected: bool = False
    heating_detected_at: datetime | None = None
    heating_not_seen: bool = False
    heating_detector_version: int | None = None
    heating_power_threshold_w: float | None = None
    heating_confirmation_seconds: int | None = None
    heating_observation_seconds: int | None = None
    heating_max_source_age_seconds: int | None = None
    spin_evidence_timestamps: tuple[datetime, ...] = ()

    def as_storage_dict(self) -> dict[str, Any]:
        """Serialize the snapshot."""
        return {
            "cycle_state": self.cycle_state.value,
            "last_transition_reason": self.last_transition_reason,
            "last_state_change": (
                self.last_state_change.isoformat()
                if self.last_state_change is not None
                else None
            ),
            "cycle_started_at": (
                self.cycle_started_at.isoformat()
                if self.cycle_started_at is not None
                else None
            ),
            "laundry_present": self.laundry_present,
            "last_unloaded_at": (
                self.last_unloaded_at.isoformat()
                if self.last_unloaded_at is not None
                else None
            ),
            "cycle_energy_start": self.cycle_energy_start,
            "cycle_energy_unit": self.cycle_energy_unit,
            "last_cycle_duration": self.last_cycle_duration,
            "last_cycle_energy": self.last_cycle_energy,
            "last_cycle_energy_unit": self.last_cycle_energy_unit,
            "final_spin_detected": self.final_spin_detected,
            "heating_detected": self.heating_detected,
            "heating_detected_at": (
                self.heating_detected_at.isoformat()
                if self.heating_detected_at is not None
                else None
            ),
            "heating_not_seen": self.heating_not_seen,
            "heating_detector_version": self.heating_detector_version,
            "heating_power_threshold_w": self.heating_power_threshold_w,
            "heating_confirmation_seconds": self.heating_confirmation_seconds,
            "heating_observation_seconds": self.heating_observation_seconds,
            "heating_max_source_age_seconds": (self.heating_max_source_age_seconds),
            "spin_evidence_timestamps": [
                timestamp.isoformat() for timestamp in self.spin_evidence_timestamps
            ],
        }

    @classmethod
    def from_storage_dict(
        cls,
        data: object,
    ) -> RuntimeSnapshot | None:
        """Recover independent data without trusting corrupt cycle timing.

        Invalid last_state_change becomes None, which forces the recovery
        policy to IDLE. Invalid optional unload/statistic fields degrade
        individually; valid laundry history is not discarded with them.
        """
        return cls.decode_storage_dict(data).snapshot

    @classmethod
    def decode_storage_dict(
        cls,
        data: object,
    ) -> SnapshotReadResult:
        """Decode once and retain safe field-level corruption evidence."""
        if not isinstance(data, dict):
            return SnapshotReadResult(None, ("snapshot",))

        invalid: set[str] = set()

        def optional(
            key: str,
            decoder: Callable[[Any], Any],
            *,
            required: bool = False,
        ) -> Any:
            raw = data.get(key)
            try:
                value = decoder(raw)
            except TypeError, ValueError, OverflowError:
                invalid.add(key)
                raise
            if value is None and (raw is not None or required):
                invalid.add(key)
            return value

        def flag(key: str) -> bool:
            raw = data.get(key, False)
            if raw is not None and not isinstance(raw, bool):
                invalid.add(key)
            # Preserve the existing legacy flag-coercion behavior.
            return bool(raw)

        try:
            cycle_state = LaundryCycleState(data["cycle_state"])
        except KeyError, TypeError, ValueError:
            invalid.add("cycle_state")
            cycle_state = None
        raw_reason: object = data.get("last_transition_reason")
        raw_laundry_present: object = data.get("laundry_present")
        reason = raw_reason if isinstance(raw_reason, str) and raw_reason else None
        laundry_present = (
            raw_laundry_present if isinstance(raw_laundry_present, bool) else None
        )
        if reason is None:
            invalid.add("last_transition_reason")
        if laundry_present is None:
            invalid.add("laundry_present")
        # Reject only after collecting every invalid identity field. None is
        # the invalid sentinel; False remains a valid laundry-present value.
        if cycle_state is None or reason is None or laundry_present is None:
            return SnapshotReadResult(None, tuple(sorted(invalid)))

        try:
            last_state_change = optional(
                "last_state_change", _optional_aware_datetime, required=True
            )
            cycle_started_at = optional(
                "cycle_started_at",
                _optional_aware_datetime,
                required=cycle_state
                in {LaundryCycleState.RUNNING, LaundryCycleState.FINAL_SPIN},
            )
            last_unloaded_at = optional("last_unloaded_at", _optional_aware_datetime)
            cycle_energy_start = optional(
                "cycle_energy_start", _safe_optional_finite_float
            )
            cycle_energy_unit = optional("cycle_energy_unit", _optional_string)
            last_cycle_duration = optional(
                "last_cycle_duration", _safe_optional_finite_float
            )
            last_cycle_energy = optional(
                "last_cycle_energy", _safe_optional_finite_float
            )
            last_cycle_energy_unit = optional(
                "last_cycle_energy_unit", _optional_string
            )
            final_spin_detected = flag("final_spin_detected")
            heating_detected = flag("heating_detected")
            heating_detected_at = optional(
                "heating_detected_at", _optional_aware_datetime
            )
            heating_not_seen = flag("heating_not_seen")
        except TypeError, ValueError, OverflowError:
            # Preserve whole-snapshot rejection when a decoder raises
            # rather than returning None, including conversion overflow.
            return SnapshotReadResult(None, tuple(sorted(invalid)))
        # A unit with no valid numeric energy value would be orphaned.
        # Keep valid amounts even if their unit is absent or corrupt, as
        # with legacy unitless snapshots. Runtime needs matching known
        # units before it can calculate a new cycle's energy consumption.
        if cycle_energy_start is None:
            cycle_energy_unit = None
        if last_cycle_energy is None:
            last_cycle_energy_unit = None
        # Recovery-only detector context degrades independently from the
        # core snapshot. Corrupt optional proof must never discard an
        # otherwise valid active cycle, laundry tracking state, or
        # statistics.
        heating_detector_version = optional(
            "heating_detector_version", _safe_optional_positive_int
        )
        heating_power_threshold_w = optional(
            "heating_power_threshold_w", _safe_optional_finite_float
        )
        heating_confirmation_seconds = optional(
            "heating_confirmation_seconds", _safe_optional_positive_int
        )
        heating_observation_seconds = optional(
            "heating_observation_seconds", _safe_optional_positive_int
        )
        heating_max_source_age_seconds = optional(
            "heating_max_source_age_seconds", _safe_optional_positive_int
        )
        raw_evidence = data.get("spin_evidence_timestamps")
        spin_evidence_timestamps = _aware_datetime_tuple_discard_invalid(raw_evidence)
        if raw_evidence is not None and (
            not isinstance(raw_evidence, list)
            or len(spin_evidence_timestamps) != len(raw_evidence)
        ):
            invalid.add("spin_evidence_timestamps")
        if heating_detected and heating_not_seen:
            # DETECTED is the stricter latched fact; a contradictory
            # NOT_SEEN bit is treated as corrupt optional context rather
            # than invalidating the entire snapshot.
            invalid.add("heating_not_seen")
            heating_not_seen = False
        if heating_not_seen and any(
            value is None
            for value in (
                heating_detector_version,
                heating_power_threshold_w,
                heating_confirmation_seconds,
                heating_observation_seconds,
                heating_max_source_age_seconds,
            )
        ):
            # Keep the rest of a valid legacy/corrupt snapshot recoverable,
            # but never grant persisted NOT_SEEN privileges without the
            # complete detector fingerprint.
            heating_not_seen = False
        snapshot = cls(
            cycle_state=cycle_state,
            last_transition_reason=reason,
            last_state_change=last_state_change,
            cycle_started_at=cycle_started_at,
            laundry_present=laundry_present,
            last_unloaded_at=last_unloaded_at,
            cycle_energy_start=cycle_energy_start,
            cycle_energy_unit=cycle_energy_unit,
            last_cycle_duration=last_cycle_duration,
            last_cycle_energy=last_cycle_energy,
            last_cycle_energy_unit=last_cycle_energy_unit,
            final_spin_detected=final_spin_detected,
            heating_detected=heating_detected,
            heating_detected_at=heating_detected_at,
            heating_not_seen=heating_not_seen,
            heating_detector_version=heating_detector_version,
            heating_power_threshold_w=heating_power_threshold_w,
            heating_confirmation_seconds=heating_confirmation_seconds,
            heating_observation_seconds=heating_observation_seconds,
            heating_max_source_age_seconds=heating_max_source_age_seconds,
            spin_evidence_timestamps=spin_evidence_timestamps,
        )
        return SnapshotReadResult(snapshot, tuple(sorted(invalid)))


def _optional_finite_float(value: Any) -> float | None:
    """Return a finite float, accepting legacy numeric strings, not bools."""
    if value is None:
        return None
    if isinstance(value, bool):
        # Preserve the decoder's existing invalid-value exception contract.
        raise ValueError  # noqa: TRY004
    number = float(value)
    if not isfinite(number):
        raise ValueError
    return number


def _optional_string(value: Any) -> str | None:
    """Return a trimmed non-empty string; discard other types locally."""
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _optional_positive_int(value: Any) -> int | None:
    """Return an optional positive integer or raise for invalid storage."""
    if value is None:
        return None
    if isinstance(value, bool):
        # Preserve the decoder's existing invalid-value exception contract.
        raise ValueError  # noqa: TRY004
    number = int(value)
    if number <= 0 or str(number) != str(value).strip():
        raise ValueError
    return number


def _safe_optional_positive_int(value: Any) -> int | None:
    """Return a positive integer, degrading corrupt optional data to None."""
    try:
        return _optional_positive_int(value)
    except TypeError, ValueError, OverflowError:
        return None


def _safe_optional_finite_float(value: Any) -> float | None:
    """Return a finite float, degrading corrupt optional data to None."""
    try:
        return _optional_finite_float(value)
    except TypeError, ValueError, OverflowError:
        return None


def _optional_aware_datetime(value: Any) -> datetime | None:
    """Return an optional timezone-aware timestamp or None if unusable."""
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    timestamp = dt_util.parse_datetime(value)
    if timestamp is None or timestamp.utcoffset() is None:
        return None
    return timestamp


def _aware_datetime_tuple_discard_invalid(value: Any) -> tuple[datetime, ...]:
    """Return valid aware timestamps, discarding only corrupt entries."""
    if not isinstance(value, list):
        return ()
    timestamps: list[datetime] = []
    for item in value:
        try:
            timestamp = _optional_aware_datetime(item)
        except TypeError, ValueError:
            # HA can raise for a well-formed but impossible calendar date.
            # Discard that optional edge just like other unusable evidence.
            continue
        if timestamp is not None:
            timestamps.append(timestamp)
    return tuple(timestamps)


class SnapshotWriteError(RuntimeError):
    """A snapshot revision could not complete its Store submission."""


class LaundryStateStore:
    """Store snapshots for all Laundry Monitor config entries."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, dict[str, Any]]] = Store(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
        )
        self._data: dict[str, dict[str, Any]] = {}
        self._loaded = False
        self._revision = 0
        self._submitted_revision = 0
        self._writer: asyncio.Task[None] | None = None
        self._progress = asyncio.Event()
        self._write_error: BaseException | None = None
        self._writer_cancelled = False

    async def async_load(self) -> None:
        """Load storage once."""
        if self._loaded:
            return

        stored = await self._store.async_load()
        # A concurrent loader may already have published a newer mapping.
        if self._loaded:
            return
        # Store handles unreadable JSON and I/O errors itself. Only report
        # a non-null, successfully loaded but malformed application payload.
        if stored is not None and not isinstance(stored, dict):
            _LOGGER.warning(
                "Runtime snapshot store rejected: invalid top-level payload; "
                "no stored cycles restored"
            )
        self._data = stored if isinstance(stored, dict) else {}
        self._loaded = True

    @callback
    def async_prune_orphans(self) -> None:
        """Publish removal of snapshots absent from the config entry registry.

        Only an initialized store is eligible. Keep registered entries even
        when disabled or unloaded. Use the same revision and writer policy
        as every checkpoint; never bypass uncertain I/O or wait at setup.
        """
        if not self._loaded:
            return
        configured = {
            entry.entry_id for entry in self._hass.config_entries.async_entries(DOMAIN)
        }
        orphan_ids = self._data.keys() - configured
        if not orphan_ids:
            return
        for entry_id in orphan_ids:
            del self._data[entry_id]
        self._async_mark_dirty()

    async def async_get(self, entry_id: str) -> RuntimeSnapshot | None:
        """Return a validated snapshot without per-entry recovery logging."""
        return (await self.async_get_for_recovery(entry_id)).snapshot

    async def async_get_for_recovery(self, entry_id: str) -> SnapshotReadResult:
        """Return a decoded snapshot and corruption evidence for recovery."""
        await self.async_load()
        if entry_id not in self._data:
            return SnapshotReadResult(None)
        return RuntimeSnapshot.decode_storage_dict(self._data[entry_id])

    @callback
    def async_schedule_save(self, entry_id: str, snapshot: RuntimeSnapshot) -> int:
        """Publish a checkpoint immediately and ensure one shared writer."""
        if not self._loaded:
            raise RuntimeError("Snapshot store must be loaded before scheduling")
        self._data[entry_id] = snapshot.as_storage_dict()
        return self._async_mark_dirty()

    @callback
    def _async_mark_dirty(self) -> int:
        """Advance the latest revision and start a writer only when idle."""
        self._revision += 1
        revision = self._revision
        if self._writer is not None:
            self._async_observe_writer_done(self._writer)
        if not self._writer_cancelled and (self._writer is None or self._writer.done()):
            self._write_error = None
            # Register the task before any executor dispatch. An eager
            # first await can otherwise be classified as HA background work.
            self._writer = self._hass.async_create_task(
                self._async_write_pending(),
                name="laundry_monitor snapshot writer",
                eager_start=False,
            )
            self._writer.add_done_callback(self._async_observe_writer_done)
        return revision

    @callback
    def _async_observe_writer_done(self, task: asyncio.Task[None]) -> None:
        """Observe cancellation before the writer coroutine entered its body."""
        if (
            task is not self._writer
            or not task.cancelled()
            or self._write_error is not None
        ):
            return
        # The body records every in-body cancellation before re-raising.
        # If it did not, no Store submission was attempted. Fail current
        # barriers, but a later checkpoint can safely retry.
        try:
            task.result()
        except asyncio.CancelledError as err:
            self._write_error = err
            _LOGGER.warning("Runtime snapshot writer cancelled before start")
            self._async_notify_progress()

    @callback
    def _async_notify_progress(self) -> None:
        """Wake barriers without making callers own the writer task."""
        self._progress.set()
        self._progress = asyncio.Event()

    async def _async_write_pending(self) -> None:
        """Submit latest complete mappings serially, without a debounce."""
        try:
            while self._submitted_revision < self._revision:
                revision = self._revision
                # Entries are replaced, not mutated. Freeze the outer mapping
                # so changes during I/O belong to the next revision.
                await self._store.async_save(dict(self._data))
                self._submitted_revision = revision
                self._async_notify_progress()
        except asyncio.CancelledError as err:
            # An executor write might still be running. Do not start a
            # competing writer with uncertain I/O ordering in this process.
            self._writer_cancelled = True
            self._write_error = err
            _LOGGER.error("Runtime snapshot writer cancelled; restart required")
            self._async_notify_progress()
            raise
        except Exception as err:
            # Keep latest data dirty. A subsequent checkpoint may retry;
            # never spin on persistent failures.
            self._write_error = err
            _LOGGER.exception("Runtime snapshot writer failed")
            self._async_notify_progress()

    async def async_wait_for_revision(self, revision: int) -> None:
        """Wait for Store submission, not a guarantee of disk durability."""
        while self._submitted_revision < revision:
            # Every unsatisfied published revision normally has a writer.
            # Keep the defensive guard for barrier/error reconciliation.
            if self._writer is not None:
                self._async_observe_writer_done(self._writer)
            if self._write_error is not None:
                raise SnapshotWriteError(
                    "Snapshot writer failed"
                ) from self._write_error
            await self._progress.wait()

    async def async_flush(self) -> None:
        """Wait for the revision visible at the start of this barrier."""
        await self.async_wait_for_revision(self._revision)

    async def async_save(
        self,
        entry_id: str,
        snapshot: RuntimeSnapshot,
    ) -> None:
        """Publish one snapshot and await its submission to Store."""
        await self.async_load()
        revision = self.async_schedule_save(entry_id, snapshot)
        await self.async_wait_for_revision(revision)

    async def async_remove(self, entry_id: str) -> None:
        """Remove one snapshot and await the revision containing its removal."""
        await self.async_load()
        if self._data.pop(entry_id, None) is not None:
            revision = self._async_mark_dirty()
            await self.async_wait_for_revision(revision)
        else:
            await self.async_flush()


def select_recovery_state(
    snapshot: RuntimeSnapshot,
    *,
    door_open: bool | None,
    activity_detected: bool,
    vibration_active: bool | None,
    now: datetime | None = None,
    tracking_enabled: bool = True,
    arming_timeout_seconds: int | None = None,
    finished_retention_seconds: int | None = None,
    max_active_snapshot_age_seconds: int | None = None,
    power_available: bool = False,
    require_final_spin_context: bool = False,
) -> LaundryCycleState:
    """Select a conservative state after restart.

    Optional policy arguments default to the legacy recovery behavior so the
    function remains useful in unit tests and migrations. Runtime setup passes
    the configured lifecycle policy explicitly.
    """
    timestamp = now or dt_util.utcnow()
    # Transition timing is mandatory for *every* cycle-state recovery.
    # A degraded snapshot retains independent laundry/statistics only.
    if snapshot.last_state_change is None:
        return LaundryCycleState.IDLE

    age = max(timestamp - snapshot.last_state_change, timedelta())
    state = snapshot.cycle_state

    if state is LaundryCycleState.ARMED:
        if door_open is not False:
            return LaundryCycleState.IDLE
        if arming_timeout_seconds is not None and age >= timedelta(
            seconds=arming_timeout_seconds
        ):
            return LaundryCycleState.IDLE
        return LaundryCycleState.ARMED

    if state in {
        LaundryCycleState.RUNNING,
        LaundryCycleState.FINAL_SPIN,
    }:
        # An absent or invalid cycle start cannot support active recovery.
        # Preserve the rest of the snapshot (e.g., laundry tracking), but
        # fall back rather than restarting a cycle with unknown timing.
        if snapshot.cycle_started_at is None:
            return LaundryCycleState.IDLE

        if max_active_snapshot_age_seconds is not None and age >= timedelta(
            seconds=max_active_snapshot_age_seconds
        ):
            return LaundryCycleState.IDLE

        if (
            state is LaundryCycleState.FINAL_SPIN
            and require_final_spin_context
            and vibration_active is not True
        ):
            return LaundryCycleState.RUNNING

        return state

    if state is LaundryCycleState.FINISHED:
        if tracking_enabled or finished_retention_seconds is None:
            return LaundryCycleState.FINISHED
        if age < timedelta(seconds=finished_retention_seconds):
            return LaundryCycleState.FINISHED
        return LaundryCycleState.IDLE

    if state is LaundryCycleState.ERROR:
        return LaundryCycleState.IDLE if power_available else LaundryCycleState.ERROR

    return LaundryCycleState.IDLE
