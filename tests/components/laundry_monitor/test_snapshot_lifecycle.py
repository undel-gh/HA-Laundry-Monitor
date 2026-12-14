"""Verify bounded writer concurrency and lifecycle against stage-2 evidence.

The gate retains the actual Store lock after a completed dispatch. It observes
checkpoint requests separately from Store submissions and backend dispatches.
"""

from __future__ import annotations

import asyncio
import json
import threading
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant import core as ha_core
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import (
    CONF_NAME,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import storage as ha_storage
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError, write_utf8_file

from custom_components.laundry_monitor import DATA_STATE_STORE, async_remove_entry
from custom_components.laundry_monitor.const import (
    CONF_CURRENT_SENSOR,
    CONF_HEATING_CONFIRMATION,
    CONF_HEATING_POWER_THRESHOLD,
    CONF_POWER_SENSOR,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
    LaundryCycleState,
)
from custom_components.laundry_monitor.runtime import LaundryMonitorRuntime
from custom_components.laundry_monitor.storage import (
    STORAGE_KEY,
    STORAGE_VERSION,
    LaundryStateStore,
    RuntimeSnapshot,
    SnapshotWriteError,
)

from ._ha_compat import MockConfigEntry


class WriteGate:
    """Observe dispatches and retain the first real Store write lock.

    Callers must pass a scoped monkeypatch context and drain tasks before
    exiting it, so HA storage fixtures can restore their own patches.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, store: LaundryStateStore):
        self.target = store._store
        self.first = asyncio.Event()
        self.release = asyncio.Event()
        self.requests = []
        self.submissions = []
        self.writes = []
        self.tasks = set()
        original_request = LaundryStateStore.async_schedule_save
        original_save = Store.async_save
        original_write = Store._async_write_data

        def request(instance, entry_id, snapshot):
            if instance is store:
                self.requests.append((entry_id, snapshot.as_storage_dict()))
            return original_request(instance, entry_id, snapshot)

        async def save(instance, data):
            if instance is self.target:
                self.submissions.append(deepcopy(data))
                task = asyncio.current_task()
                assert task is not None
                self.tasks.add(task)
            await original_save(instance, data)

        async def write(instance, data):
            if instance is not self.target:
                await original_write(instance, data)
                return
            self.writes.append(deepcopy(data["data"]))
            await original_write(instance, data)
            if len(self.writes) == 1:
                self.first.set()
                await self.release.wait()

        monkeypatch.setattr(LaundryStateStore, "async_schedule_save", request)
        monkeypatch.setattr(Store, "async_save", save)
        monkeypatch.setattr(Store, "_async_write_data", write)

    async def wait_for_requests(self, count: int) -> None:
        """Wait for checkpoint capture without relying on disk speed."""
        async with asyncio.timeout(10):
            while len(self.requests) < count:
                await asyncio.sleep(0)
        assert len(self.requests) == count


async def _entry(
    hass: HomeAssistant, prefix: str, *, heating: bool = False
) -> MockConfigEntry:
    """Set up an actual immature running cycle with a vibration source."""
    power = f"sensor.{prefix}_power"
    vibration = f"binary_sensor.{prefix}_vibration"
    hass.states.async_set(power, "45")
    hass.states.async_set(vibration, STATE_OFF)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=prefix,
        data={
            CONF_NAME: prefix,
            CONF_POWER_SENSOR: power,
            CONF_VIBRATION_SENSOR: vibration,
            CONF_TRACK_LAUNDRY: True,
        },
        options=(
            {CONF_HEATING_POWER_THRESHOLD: 1000.0, CONF_HEATING_CONFIRMATION: 1}
            if heating
            else {}
        ),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.async_set_cycle_state(
        LaundryCycleState.RUNNING, "test_running"
    )
    await hass.async_block_till_done()
    return entry


def _edge(hass: HomeAssistant, prefix: str) -> None:
    entity = f"binary_sensor.{prefix}_vibration"
    hass.states.async_set(entity, STATE_OFF)
    hass.states.async_set(entity, STATE_ON)


async def _readback(hass: HomeAssistant):
    payload = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
    assert payload is not None
    return payload


@pytest.mark.parametrize("operation", ["reload", "remove"])
async def test_bounded_concurrent_entries_lifecycle(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    """Check latest shared data and graceful lifecycle behind a busy writer."""
    a = await _entry(hass, "pressure_a")
    b = await _entry(hass, "pressure_b")
    runtime = a.runtime_data
    store = runtime.state_store
    assert b.runtime_data.state_store is store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        lifecycle = None
        try:
            _edge(hass, "pressure_a")
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            _edge(hass, "pressure_b")
            await gate.wait_for_requests(2)
            _edge(hass, "pressure_a")
            await gate.wait_for_requests(3)
            runtime.async_mark_unloaded()
            await gate.wait_for_requests(4)
            assert len(gate.writes) == 1
            assert len(gate.submissions) == len(gate.tasks) == 1
            assert all(not task.done() for task in gate.tasks)
            # Graceful reload/removal must first pass the final unload save.
            if operation == "reload":
                lifecycle = asyncio.create_task(
                    hass.config_entries.async_reload(a.entry_id)
                )
            else:
                lifecycle = asyncio.create_task(
                    hass.config_entries.async_remove(a.entry_id)
                )
            await gate.wait_for_requests(5)
            assert not lifecycle.done()
            assert len(gate.writes) == 1
            final = deepcopy(store._data)
            assert final[a.entry_id]["laundry_present"] is False
            assert len(final[a.entry_id]["spin_evidence_timestamps"]) == 2
            assert len(final[b.entry_id]["spin_evidence_timestamps"]) == 1
        finally:
            gate.release.set()
            if lifecycle is not None:
                await asyncio.wait_for(lifecycle, timeout=10)
            await hass.async_block_till_done()

        assert all(task.done() for task in gate.tasks)
        assert gate.writes[:2] == [gate.submissions[0], final]
        payload = await _readback(hass)
        assert payload[b.entry_id] == final[b.entry_id]
        assert runtime._remove_source_listener is None
        assert runtime._remove_source_report_listener is None
        if operation == "reload":
            assert a.runtime_data is not runtime
            assert a.runtime_data.cycle_state is LaundryCycleState.RUNNING
            assert a.runtime_data.laundry_present is False
            assert a.runtime_data.final_spin_evidence_count == 2
            assert payload[a.entry_id] == final[a.entry_id]
            assert len(gate.requests) == 5
            assert len(gate.submissions) == len(gate.writes) == 2
            assert len(gate.tasks) == 1
        else:
            assert hass.config_entries.async_get_entry(a.entry_id) is None
            assert a.entry_id not in payload
            assert len(gate.requests) == 5
            assert len(gate.submissions) == len(gate.writes) == 3
            assert len(gate.tasks) == 2
            # A source report after removal cannot recreate the old snapshot.
            _edge(hass, "pressure_a")
            await hass.async_block_till_done()
            assert len(gate.submissions) == 3
            assert a.entry_id not in await _readback(hass)
        # A stale callback from the previous runtime cannot publish a checkpoint.
        runtime._schedule_snapshot_save()
        await hass.async_block_till_done()
        assert len(gate.requests) == 5
        assert len(gate.submissions) == (2 if operation == "reload" else 3)


def _snapshot() -> RuntimeSnapshot:
    now = dt_util.utcnow()
    return RuntimeSnapshot(
        cycle_state=LaundryCycleState.RUNNING,
        last_transition_reason="test_running",
        last_state_change=now,
        cycle_started_at=now,
        laundry_present=True,
    )


async def test_bounded_cancelled_waiter_does_not_cancel_writer(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling a revision barrier leaves the shared writer running."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_load()
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        task = asyncio.create_task(store.async_save("a", first))
        waiter = None
        try:
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            waiter = asyncio.create_task(store.async_save("a", latest))
            await gate.wait_for_requests(2)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert await store.async_get("a") == latest
            assert len(gate.writes) == 1
        finally:
            gate.release.set()
            await asyncio.wait_for(task, timeout=10)
            if waiter is not None and not waiter.done():
                waiter.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await waiter

        # The writer, not a lifecycle waiter, owns the dirty revision.
        await store.async_flush()
        assert len(gate.requests) == 2
        assert len(gate.tasks) == 1
        assert len(gate.writes) == 2
        assert (await _readback(hass))["a"] == latest.as_storage_dict()
        await store.async_save("b", first)
        assert len(gate.writes) == 3
        assert await _readback(hass) == {
            "a": latest.as_storage_dict(),
            "b": first.as_storage_dict(),
        }


async def test_bounded_write_error_and_next_checkpoint(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A handled write error leaves memory ahead of persisted data."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_save("a", first)
    original_write = Store._async_write_data

    async def fail(instance, data):
        if instance is store._store:
            raise WriteError("synthetic snapshot write failure")
        await original_write(instance, data)

    with monkeypatch.context() as probe:
        probe.setattr(Store, "_async_write_data", fail)
        await store.async_save("a", latest)

    assert "synthetic snapshot write failure" in caplog.text
    assert await store.async_get("a") == latest
    assert (await _readback(hass))["a"] == first.as_storage_dict()
    await store.async_save("b", first)
    assert await _readback(hass) == {
        "a": latest.as_storage_dict(),
        "b": first.as_storage_dict(),
    }


@pytest.mark.parametrize("in_flight", [False, True])
async def test_bounded_stopping_final_write(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    in_flight: bool,
) -> None:
    """Drain the shared writer before Store's FINAL_WRITE event."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_save("a", first)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        previous = hass.state
        try:
            if in_flight:
                store.async_schedule_save("a", first)
                await asyncio.wait_for(gate.first.wait(), timeout=10)
            else:
                gate.release.set()
            hass.set_state(CoreState.stopping)
            store.async_schedule_save("a", latest)
            revision = store.async_schedule_save("b", first)
            assert len(gate.writes) == int(in_flight)
            assert await store.async_get("a") == latest
            gate.release.set()
            # This is the barrier a runtime STOP listener must pass.
            await asyncio.wait_for(store.async_wait_for_revision(revision), timeout=10)
            assert len(gate.writes) == int(in_flight)
            hass.set_state(CoreState.final_write)
            hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
            await hass.async_block_till_done()
        finally:
            gate.release.set()
            try:
                await hass.async_block_till_done()
            finally:
                hass.set_state(previous)

        expected = {"a": latest.as_storage_dict(), "b": first.as_storage_dict()}
        assert len(gate.writes) == 1 + int(in_flight)
        assert gate.writes[-1] == expected
        assert await _readback(hass) == expected


async def test_bounded_mixed_checkpoints(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Count heating, vibration and transition checkpoints with real state reports."""
    entry = await _entry(hass, "mixed", heating=True)
    runtime = entry.runtime_data
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, runtime.state_store)
        gate.release.set()
        # Keep a monotonic synthetic detector clock throughout the short sequence.
        # No wall-clock wait or change to the actual persistence mechanism.
        now = dt_util.utcnow()
        with monkeypatch.context() as clock:
            clock.setattr(dt_util, "utcnow", lambda: now)
            hass.states.async_set("sensor.mixed_power", "1200")
            await hass.async_block_till_done()
            assert gate.submissions == []
            assert runtime.heating_detector._last_power_update_at == now
            now += timedelta(seconds=1)
            runtime._async_cycle_statistics_tick(now)
            await hass.async_block_till_done()
            assert len(gate.submissions) == 1
            saved = gate.submissions[0][entry.entry_id]
            assert saved["heating_detected"] is True
            assert saved["heating_detected_at"] == now.isoformat()

            hass.states.async_set("sensor.mixed_power", "45")
            await hass.async_block_till_done()
            assert len(gate.submissions) == 1
            _edge(hass, "mixed")
            await hass.async_block_till_done()
            assert len(gate.submissions) == 2
            assert runtime.async_set_cycle_state(
                LaundryCycleState.FINAL_SPIN, "test_final_spin"
            )
            await hass.async_block_till_done()
            assert len(gate.submissions) == 3
            assert runtime.async_set_cycle_state(
                LaundryCycleState.FINISHED, "test_finished"
            )
            await hass.async_block_till_done()
            assert len(gate.submissions) == 4
            runtime.async_mark_unloaded()
            await hass.async_block_till_done()
        assert len(gate.requests) == len(gate.tasks) == 5
        assert len(gate.submissions) == len(gate.writes) == 5
        assert gate.submissions == gate.writes
        assert (await _readback(hass))[entry.entry_id]["cycle_state"] == "idle"


async def test_bounded_unexpected_error_retains_dirty_mapping(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unexpected failures surface to barriers and retry only on a new request."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_save("a", first)
    calls = 0
    original_save = Store.async_save

    async def fail(instance, data):
        nonlocal calls
        if instance is store._store:
            calls += 1
            raise RuntimeError("unexpected synthetic save failure")
        await original_save(instance, data)

    with monkeypatch.context() as probe:
        probe.setattr(Store, "async_save", fail)
        with pytest.raises(RuntimeError, match="Snapshot writer failed"):
            await store.async_save("a", latest)
        await hass.async_block_till_done()
        assert calls == 1
        assert await store.async_get("a") == latest
        with pytest.raises(RuntimeError, match="Snapshot writer failed"):
            await store.async_flush()
        assert calls == 1
    assert "unexpected synthetic save failure" in caplog.text
    assert (await _readback(hass))["a"] == first.as_storage_dict()
    await store.async_save("b", first)
    assert await _readback(hass) == {
        "a": latest.as_storage_dict(),
        "b": first.as_storage_dict(),
    }


async def test_bounded_writer_cancellation_fails_closed(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Never start competing I/O after direct cancellation of the writer."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        try:
            store.async_schedule_save("a", first)
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            revision = store.async_schedule_save("a", latest)
            writer = store._writer
            assert writer is not None
            writer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await writer
            with pytest.raises(RuntimeError, match="Snapshot writer failed"):
                await store.async_wait_for_revision(revision)
            assert await store.async_get("a") == latest
            # A subsequent request still updates diagnostics, but cannot
            # dispatch another write with uncertain executor ordering.
            with pytest.raises(RuntimeError, match="Snapshot writer failed"):
                await store.async_save("b", first)
            assert store._writer is writer
            assert len(gate.tasks) == len(gate.submissions) == len(gate.writes) == 1
            assert await store.async_get("b") == first
        finally:
            gate.release.set()
            await hass.async_block_till_done()
    assert "Runtime snapshot writer cancelled; restart required" in caplog.text
    assert await _readback(hass) == {"a": first.as_storage_dict()}


async def test_bounded_revision_barrier_does_not_wait_for_later_write(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A completed target revision is independent of later dirty work."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    first_dispatched = asyncio.Event()
    second_dispatched = asyncio.Event()
    release_first = asyncio.Event()
    release_second = asyncio.Event()
    original_save = Store.async_save
    calls = 0

    async def save(instance, data):
        nonlocal calls
        await original_save(instance, data)
        if instance is store._store:
            calls += 1
            if calls == 1:
                first_dispatched.set()
                await release_first.wait()
            elif calls == 2:
                second_dispatched.set()
                await release_second.wait()

    with monkeypatch.context() as probe:
        probe.setattr(Store, "async_save", save)
        waiter = asyncio.create_task(store.async_save("a", first))
        try:
            await asyncio.wait_for(first_dispatched.wait(), timeout=10)
            revision = store.async_schedule_save("b", latest)
            assert not waiter.done()
            release_first.set()
            await asyncio.wait_for(second_dispatched.wait(), timeout=10)
            await asyncio.wait_for(waiter, timeout=10)
            writer = store._writer
            assert writer is not None and not writer.done()
            assert store._submitted_revision < revision
        finally:
            release_first.set()
            release_second.set()
            await hass.async_block_till_done()
            await asyncio.wait_for(waiter, timeout=10)
        await store.async_wait_for_revision(revision)
        assert calls == 2
    assert await _readback(hass) == {
        "a": first.as_storage_dict(),
        "b": latest.as_storage_dict(),
    }


async def test_bounded_core_shutdown_drains_runtime_checkpoint(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run actual HA shutdown with a pre-existing, gated snapshot writer."""
    entry = await _entry(hass, "shutdown")
    runtime = entry.runtime_data
    store = runtime.state_store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        released_during_stop = False

        async def release_on_stop(_event):
            nonlocal released_during_stop
            try:
                await gate.wait_for_requests(3)
                assert runtime._stopping
                assert len(gate.submissions) == 1
                released_during_stop = True
            finally:
                gate.release.set()

        try:
            _edge(hass, "shutdown")
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            runtime.async_mark_unloaded()
            await gate.wait_for_requests(2)
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, release_on_stop)
            await hass.async_stop(force=True)
        finally:
            gate.release.set()

        assert hass.state is CoreState.stopped
        assert released_during_stop
        assert runtime._remove_source_listener is None
        assert runtime._remove_source_report_listener is None
        assert runtime._remove_stop_listener is None
        assert len(gate.requests) == 3
        assert len(gate.submissions) == len(gate.writes) == 2
        assert len(gate.tasks) == 1
        assert all(task.done() for task in gate.tasks)
        expected = gate.requests[-1][1]
        assert expected["laundry_present"] is False
        assert len(expected["spin_evidence_timestamps"]) == 1
        assert gate.writes[-1][entry.entry_id] == expected
        assert (await _readback(hass))[entry.entry_id] == expected


async def test_bounded_remove_quiesces_retained_runtime(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The remove hook must quiesce even if failed unload retained runtime_data."""
    entry = await _entry(hass, "retained")
    runtime = entry.runtime_data
    store = runtime.state_store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        gate.release.set()
        # Exercise the integration remove hook with a retained runtime, not
        # Core's complete failed-platform-unload state machine.
        await async_remove_entry(hass, entry)
        assert runtime._stopping
        assert runtime._remove_source_listener is None
        assert runtime._remove_stop_listener is None
        assert runtime._retired
        # A late STOP call must not recreate the deleted snapshot.
        await runtime.async_stop()
        runtime._schedule_snapshot_save()
        _edge(hass, "retained")
        await hass.async_block_till_done()
        assert gate.requests == []
        assert gate.submissions == gate.writes == [{}]
        assert entry.entry_id not in await _readback(hass)


async def test_bounded_late_load_cannot_overwrite_latest_mapping(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second completing load must not replace a published checkpoint."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    waiting = asyncio.Event()
    release = asyncio.Event()
    calls = 0
    original_load = Store.async_load

    async def load(instance):
        nonlocal calls
        if instance is not store._store:
            return await original_load(instance)
        calls += 1
        if calls == 1:
            waiting.set()
            await release.wait()
        return {"a": first.as_storage_dict()}

    with monkeypatch.context() as probe:
        probe.setattr(Store, "async_load", load)
        pending = asyncio.create_task(store.async_load())
        try:
            await asyncio.wait_for(waiting.wait(), timeout=10)
            await store.async_load()
            await store.async_save("a", latest)
        finally:
            release.set()
            await asyncio.wait_for(pending, timeout=10)
        assert calls == 2
        assert await store.async_get("a") == latest
    assert (await _readback(hass))["a"] == latest.as_storage_dict()


async def test_bounded_schedule_requires_loaded_store(
    hass: HomeAssistant,
) -> None:
    """Reject a premature checkpoint without publishing or starting a writer."""
    store = LaundryStateStore(hass)
    with pytest.raises(RuntimeError, match="Snapshot store must be loaded"):
        store.async_schedule_save("a", _snapshot())
    assert store._revision == 0
    assert store._writer is None
    assert await store.async_get("a") is None


async def test_bounded_absent_remove_waits_for_pending_revision(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Idempotent removal waits for existing dirty work without adding a write."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        waiter = None
        try:
            store.async_schedule_save("a", first)
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            revision = store.async_schedule_save("a", latest)
            waiter = asyncio.create_task(store.async_remove("missing"))
            await asyncio.sleep(0)
            assert not waiter.done()
            assert store._revision == revision
            assert len(gate.submissions) == 1
        finally:
            gate.release.set()
            await hass.async_block_till_done()
            if waiter is not None:
                await asyncio.wait_for(waiter, timeout=10)
        assert store._submitted_revision == revision
        assert len(gate.tasks) == 1
        assert len(gate.submissions) == len(gate.writes) == 2
        await store.async_remove("missing")
        assert store._revision == revision
        assert len(gate.submissions) == 2
    assert await _readback(hass) == {"a": latest.as_storage_dict()}


async def test_bounded_quiesce_then_concurrent_stop(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Quiescence does not discharge the final checkpoint of a started runtime."""
    entry = await _entry(hass, "quiesced")
    runtime = entry.runtime_data
    store = runtime.state_store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        runtime.async_quiesce()
        runtime.async_quiesce()
        assert runtime._stop_revision is None
        assert runtime._remove_stop_listener is None
        assert gate.requests == []
        tasks = []
        try:
            tasks.append(asyncio.create_task(runtime.async_stop()))
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            tasks.append(asyncio.create_task(runtime.async_stop()))
            await asyncio.sleep(0)
            assert all(not task.done() for task in tasks)
            assert len(gate.requests) == len(gate.submissions) == 1
        finally:
            gate.release.set()
            if tasks:
                await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)
            await hass.async_block_till_done()
        await runtime.async_stop()
        assert len(gate.requests) == len(gate.writes) == 1
        assert runtime._stop_revision == store._submitted_revision
        assert (await _readback(hass))[entry.entry_id] == gate.requests[0][1]


@pytest.mark.parametrize("during_restore", [False, True])
async def test_bounded_quiesce_incomplete_start_preserves_snapshot(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    during_restore: bool,
) -> None:
    """A runtime stopped before startup completes cannot overwrite recovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Incomplete startup",
        data={CONF_NAME: "Incomplete startup", CONF_POWER_SENSOR: "sensor.cold_power"},
    )
    hass.states.async_set("sensor.cold_power", "45")
    store = LaundryStateStore(hass)
    first = _snapshot()
    await store.async_save(entry.entry_id, first)
    runtime = LaundryMonitorRuntime(hass=hass, entry=entry, state_store=store)
    revision = store._revision
    waiting = asyncio.Event()
    release = asyncio.Event()
    original_get = LaundryStateStore.async_get_for_recovery

    async def get(instance, entry_id):
        if instance is store:
            waiting.set()
            await release.wait()
        return await original_get(instance, entry_id)

    with monkeypatch.context() as probe:
        probe.setattr(LaundryStateStore, "async_get_for_recovery", get)
        start = None
        try:
            if during_restore:
                start = asyncio.create_task(runtime.async_start())
                await asyncio.wait_for(waiting.wait(), timeout=10)
            runtime.async_quiesce()
            await runtime.async_stop()
        finally:
            release.set()
            if start is not None:
                assert await asyncio.wait_for(start, timeout=10) is False
        if not during_restore:
            assert await runtime.async_start() is False
        await runtime.async_stop()
        assert runtime._stopping
        assert not runtime._started
        assert runtime._stop_revision is None
        assert runtime._remove_source_listener is None
        assert runtime._remove_source_report_listener is None
        assert runtime._remove_stop_listener is None
        assert store._revision == revision
    assert (await _readback(hass))[entry.entry_id] == first.as_storage_dict()


@pytest.mark.parametrize(
    "other_entry", [False, True], ids=["last-entry", "other-entry"]
)
async def test_bounded_core_remove_after_writer_cancellation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    other_entry: bool,
) -> None:
    """Characterize Core removal despite failure to persist the deletion."""
    entry = await _entry(hass, "orphan")
    runtime = entry.runtime_data
    store = runtime.state_store
    # Keep a configured but unloaded entry in the second scenario. Its
    # snapshot must not be mistaken for an orphan just because it is unloaded.
    other = None
    if other_entry:
        other = await _entry(hass, "preserved")
        assert await hass.config_entries.async_unload(other.entry_id)
        await hass.async_block_till_done()
    before = await _readback(hass)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        try:
            _edge(hass, "orphan")
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            runtime.async_mark_unloaded()
            await gate.wait_for_requests(2)
            writer = store._writer
            assert writer is not None
            writer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await writer
            latest = await store.async_get(entry.entry_id)
            assert latest is not None
            assert latest.laundry_present is False
            persisted = await _readback(hass)
            assert persisted[entry.entry_id]["laundry_present"] is True

            result = await hass.config_entries.async_remove(entry.entry_id)
            await hass.async_block_till_done()
            assert result["require_restart"] is True
            assert hass.config_entries.async_get_entry(entry.entry_id) is None
            assert await store.async_get(entry.entry_id) is None
            assert runtime._retired
            await runtime.async_stop()
            runtime._schedule_snapshot_save()
            _edge(hass, "orphan")
            await hass.async_block_till_done()
            assert len(gate.tasks) == len(gate.submissions) == len(gate.writes) == 1
        finally:
            gate.release.set()
            await hass.async_block_till_done()

    assert "Error calling entry remove callback" in caplog.text
    # A fresh integration store reads the persisted orphan. This models
    # loss of the singleton, not a complete HA process restart.
    fresh = LaundryStateStore(hass)
    orphan = await fresh.async_get(entry.entry_id)
    assert orphan is not None
    assert orphan.as_storage_dict() == persisted[entry.entry_id]
    assert await _readback(hass) == persisted
    if other is not None:
        assert hass.config_entries.async_get_entry(other.entry_id) is other
        assert persisted[other.entry_id] == before[other.entry_id]
        preserved = await fresh.async_get(other.entry_id)
        assert preserved is not None
        assert preserved.as_storage_dict() == before[other.entry_id]
    else:
        assert set(persisted) == {entry.entry_id}


async def test_bounded_retire_while_stop_waits(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retirement wins over an already captured, in-flight final checkpoint."""
    entry = await _entry(hass, "retiring")
    runtime = entry.runtime_data
    store = runtime.state_store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        stop = None
        removal = None
        try:
            stop = asyncio.create_task(runtime.async_stop())
            await asyncio.wait_for(gate.first.wait(), timeout=10)
            revision = store._revision
            removal = asyncio.create_task(async_remove_entry(hass, entry))
            async with asyncio.timeout(10):
                while not runtime._retired:
                    await asyncio.sleep(0)
            assert store._revision == revision + 1
            assert await store.async_get(entry.entry_id) is None
            await runtime.async_stop()
            runtime._schedule_snapshot_save()
            assert len(gate.requests) == 1
            assert not stop.done()
            assert not removal.done()
        finally:
            gate.release.set()
            await hass.async_block_till_done()
            if stop is not None:
                await asyncio.wait_for(stop, timeout=10)
            if removal is not None:
                await asyncio.wait_for(removal, timeout=10)
        assert len(gate.tasks) == 1
        assert len(gate.submissions) == len(gate.writes) == 2
        assert gate.writes[-1] == {}
        assert await _readback(hass) == {}


# Capture native dispatch at collection, before function-scoped storage mocks.
_NATIVE_STORE_WRITE = Store._async_write_data
_NATIVE_FILE_IO = getattr(ha_storage, "_FileStoreIO", None)


class ExecutorWriteGate:
    """Hold real executor work in adapter or native Store dispatch mode."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        store: LaundryStateStore,
        path: Path,
        *,
        native: bool = False,
    ) -> None:
        self.path = path
        self.started = asyncio.Event()
        self.finished = asyncio.Event()
        self.release = threading.Event()
        self.submissions = []
        self.thread_ids = []
        self.futures = []
        self.background = []
        self.dispatch_states = []
        self.dispatch_jobs = []
        self.completions = []
        self.worker_errors = []
        target = store._store
        hass = target.hass
        loop = hass.loop
        original_write = Store._async_write_data

        native_io = getattr(target, "_io", None)
        self.expected_job = (
            ("_write" if native_io is not None else "_write_prepared_data")
            if native
            else "write_utf8_file"
        )
        original_executor = HomeAssistant.async_add_executor_job
        original_bound_executor = hass.async_add_executor_job

        def run_worker(index, done, job, args):
            self.thread_ids.append(threading.get_ident())
            try:
                if index == 1:
                    loop.call_soon_threadsafe(self.started.set)
                    assert self.release.wait(timeout=20), "Executor gate not released"
                job(*args)
            except BaseException as err:
                # A cancelled Future cannot report a late worker exception.
                self.worker_errors.append(err)
                raise
            finally:
                loop.call_soon_threadsafe(done.set)
                if index == 1:
                    loop.call_soon_threadsafe(self.finished.set)

        def dispatch(job, *args):
            owner = getattr(job, "__self__", None)
            if owner is target or (native_io is not None and owner is native_io):
                return dispatch_gated(job, *args)
            return original_bound_executor(job, *args)

        def dispatch_gated(job, *args):
            done = asyncio.Event()
            self.completions.append(done)
            future = original_executor(
                hass, run_worker, len(self.completions), done, job, args
            )
            self.futures.append(future)
            self.background.append(future in hass._background_tasks)
            self.dispatch_states.append(hass.state)
            self.dispatch_jobs.append(job.__name__)
            return future

        async def write(instance, data):
            if instance is not target:
                await original_write(instance, data)
                return
            self.submissions.append(deepcopy(data["data"]))
            if native:
                await _NATIVE_STORE_WRITE(instance, data)
            else:
                await dispatch_gated(write_utf8_file, str(path), json.dumps(data))

        if native:
            # Exercise each Core's original serialization and dispatch,
            # redirecting only the isolated output path and worker gate.
            monkeypatch.setattr(target, "path", str(path))
            if native_io is not None:
                # The official fixture replaces _FileStoreIO with a subclass
                # whose async_write only updates a dictionary. Restore the
                # native dispatch on this object, not the global fixture.
                assert _NATIVE_FILE_IO is not None
                assert isinstance(native_io, _NATIVE_FILE_IO)
                assert native_io._write.__func__ is _NATIVE_FILE_IO._write
                monkeypatch.setattr(native_io, "path", str(path))
                native_write = _NATIVE_FILE_IO.async_write.__get__(native_io)
                monkeypatch.setattr(native_io, "async_write", native_write)
                assert native_io.async_write is native_write
            # Fixtures can override the executor method on the instance. Patch
            # the concrete instance, and preserve the original bound method
            # for unrelated jobs. Gated jobs use the real Core implementation.
            monkeypatch.setattr(hass, "async_add_executor_job", dispatch)
            assert target.hass.async_add_executor_job is dispatch
            if native_io is not None:
                assert native_io._hass.async_add_executor_job is dispatch
        monkeypatch.setattr(Store, "_async_write_data", write)

    async def read(self):
        """Read the actual test file, independent of HA fixture storage."""
        envelope = await asyncio.to_thread(self.path.read_text, encoding="utf-8")
        return json.loads(envelope)["data"]

    async def drain(self) -> None:
        """Release and observe thread completion even after Future cancellation."""
        self.release.set()
        if self.completions:
            await asyncio.wait_for(
                asyncio.gather(*(done.wait() for done in self.completions)), timeout=10
            )
        assert not self.worker_errors
        assert self.dispatch_jobs == [self.expected_job] * len(self.submissions)


@pytest.mark.parametrize("native", [False, True], ids=["adapter", "native"])
@pytest.mark.parametrize("unsafe_bypass", [False, True])
async def test_bounded_cancel_during_executor_write(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    unsafe_bypass: bool,
    native: bool,
) -> None:
    """An asyncio cancellation does not stop already running file work."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = ExecutorWriteGate(
            probe, store, tmp_path / "snapshot.json", native=native
        )
        try:
            store.async_schedule_save("a", first)
            await asyncio.wait_for(gate.started.wait(), timeout=10)
            assert len(gate.thread_ids) == 1
            assert gate.background == [False]
            assert gate.thread_ids[0] != threading.get_ident()
            revision = store.async_schedule_save("a", latest)
            writer = store._writer
            assert writer is not None
            writer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await writer
            assert not gate.finished.is_set()
            assert gate.futures[0].cancelled()
            assert store._writer_cancelled
            assert store._submitted_revision < revision
            assert await store.async_get("a") == latest
            with pytest.raises(RuntimeError, match="Snapshot writer failed"):
                await store.async_wait_for_revision(revision)
            with pytest.raises(RuntimeError, match="Snapshot writer failed"):
                await store.async_save("b", first)
            assert store._writer is writer
            assert len(gate.submissions) == 1
            assert not gate.finished.is_set()

            if unsafe_bypass:
                # Deliberately bypass the integration's fail-closed policy
                # only in this isolated control. The original Store lock
                # was released by cancellation while its thread still ran.
                newer = {
                    "a": latest.as_storage_dict(),
                    "b": first.as_storage_dict(),
                }
                await asyncio.wait_for(store._store.async_save(newer), timeout=10)
                assert await gate.read() == newer
                assert len(gate.thread_ids) == 2
                assert gate.thread_ids[0] != gate.thread_ids[1]
                assert not gate.finished.is_set()
        finally:
            await gate.drain()
            await hass.async_block_till_done()

        # The older thread completed after cancellation. In the bypass
        # control it overwrote the newer file despite Store's async lock.
        assert await gate.read() == {"a": first.as_storage_dict()}
        assert len(gate.submissions) == (2 if unsafe_bypass else 1)
        assert await store.async_get("a") == latest
        assert await store.async_get("b") == first
    assert "Runtime snapshot writer cancelled; restart required" in caplog.text


@pytest.mark.parametrize("native", [False, True], ids=["adapter", "native"])
@pytest.mark.parametrize(
    "mode", ["stop-release", "final-write-release", "timeout", "stop-created"]
)
async def test_bounded_core_shutdown_timeout_with_executor_write(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    mode: str,
    native: bool,
) -> None:
    """Exercise corrected registration and STOP failure reporting."""
    stop_tasks = []
    original_stop = LaundryMonitorRuntime._async_handle_stop

    async def observe_stop(runtime, event):
        task = asyncio.current_task()
        assert task is not None
        stop_tasks.append(task)
        await original_stop(runtime, event)

    with monkeypatch.context() as observe:
        observe.setattr(LaundryMonitorRuntime, "_async_handle_stop", observe_stop)
        entry = await _entry(hass, "timeout")
    runtime = entry.runtime_data
    store = runtime.state_store
    stop_created = mode == "stop-created"
    timeout = mode == "timeout"
    stop_timeout = mode in ("final-write-release", "timeout")
    with monkeypatch.context() as probe:
        gate = ExecutorWriteGate(
            probe, store, tmp_path / "snapshot.json", native=native
        )
        probe.setattr(
            ha_core, "STOP_STAGE_SHUTDOWN_TIMEOUT", 0.2 if stop_timeout else 2
        )
        probe.setattr(
            ha_core, "FINAL_WRITE_STAGE_SHUTDOWN_TIMEOUT", 0.2 if timeout else 2
        )
        final_write_seen = False
        cancelled_at_final_write = False

        async def on_stop(_event):
            if mode == "stop-release":
                async with asyncio.timeout(10):
                    while runtime._stop_revision is None:
                        await asyncio.sleep(0)
                gate.release.set()

        async def on_final_write(_event):
            nonlocal final_write_seen, cancelled_at_final_write
            final_write_seen = True
            if stop_created:
                await asyncio.wait_for(gate.started.wait(), timeout=10)
                gate.release.set()
            else:
                cancelled_at_final_write = gate.futures[0].cancelled()
                if mode == "final-write-release":
                    gate.release.set()

        try:
            if not stop_created:
                _edge(hass, "timeout")
                await asyncio.wait_for(gate.started.wait(), timeout=10)
                assert gate.thread_ids[0] != threading.get_ident()
                assert gate.background == [False]
                runtime.async_mark_unloaded()
                writer = store._writer
                assert writer is not None
                assert not writer.done()
                assert writer in hass._tasks
            else:
                writer = store._writer
                assert writer is not None and writer.done()
                assert gate.submissions == []
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop)
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, on_final_write)
            await asyncio.wait_for(hass.async_stop(force=True), timeout=10)

            assert len(stop_tasks) == 1
            stop_task = stop_tasks[0]
            assert stop_task.done()
            # Even a failed persistence barrier is explicitly reported by
            # STOP, not leaked as an unretrieved task exception.
            await stop_task

            assert hass.state is CoreState.stopped
            assert final_write_seen
            assert not cancelled_at_final_write
            assert runtime._stopping
            assert runtime._remove_source_listener is None
            assert runtime._remove_source_report_listener is None
            assert runtime._remove_stop_listener is None
            revision = runtime._stop_revision
            assert revision is not None
            latest = await store.async_get(entry.entry_id)
            assert latest is not None
            assert latest.laundry_present is stop_created
            assert len(latest.spin_evidence_timestamps) == int(not stop_created)
            if stop_created:
                assert store._writer is not writer
                writer = store._writer
            assert writer is not None and writer.done()
            if not timeout:
                assert not writer.cancelled()
                assert not store._writer_cancelled
                assert not gate.futures[0].cancelled()
                assert store._submitted_revision == revision
                assert gate.finished.is_set()
                assert len(gate.submissions) == (1 if stop_created else 2)
                # The final-write event runs eagerly, or the pre-STOP
                # writer is no longer in Core's current foreground set.
                assert gate.background == ([True] if stop_created else [False, True])
                assert gate.dispatch_states[-1] is CoreState.final_write
                await store.async_wait_for_revision(revision)
                assert await gate.read() == {entry.entry_id: latest.as_storage_dict()}
            else:
                assert writer.cancelled()
                assert store._writer_cancelled
                assert gate.futures[0].cancelled()
                assert not gate.finished.is_set()
                assert store._submitted_revision < revision
                assert len(gate.submissions) == 1
                assert gate.background == [False]
                with pytest.raises(SnapshotWriteError, match="Snapshot writer failed"):
                    await store.async_wait_for_revision(revision)
                # The event listener catches only this typed failure.
                # Explicit lifecycle callers continue to receive it.
                with pytest.raises(SnapshotWriteError) as err:
                    await runtime.async_stop()
                assert err.value.__cause__ is store._write_error
                assert isinstance(err.value.__cause__, asyncio.CancelledError)
        finally:
            await gate.drain()
            if stop_tasks:
                await asyncio.wait_for(
                    asyncio.gather(*stop_tasks, return_exceptions=True), timeout=10
                )

        assert await gate.read() == gate.submissions[-1]
        assert gate.submissions[0][entry.entry_id]["laundry_present"] is True
        assert gate.submissions[-1][entry.entry_id]["laundry_present"] is (
            timeout or stop_created
        )

    assert ("Timed out waiting for integrations to stop" in caplog.text) is stop_timeout
    assert ("Timed out waiting for final writes to complete" in caplog.text) is timeout
    cancelled = "Runtime snapshot writer cancelled; restart required" in caplog.text
    assert cancelled is timeout
    assert (
        "Runtime snapshot final checkpoint failed during shutdown" in caplog.text
    ) is timeout


async def test_bounded_same_turn_checkpoints_coalesce_before_dispatch(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Capture synchronously but dispatch the latest mapping on the next turn."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        gate.release.set()
        first_revision = store.async_schedule_save("a", first)
        writer = store._writer
        assert writer is not None and writer in hass._tasks
        revision = store.async_schedule_save("a", latest)
        final_revision = store.async_schedule_save("b", first)
        assert (first_revision, revision, final_revision) == (1, 2, 3)
        assert store._writer is writer
        assert gate.submissions == gate.writes == []
        assert store._submitted_revision == 0
        assert await store.async_get("a") == latest
        assert await store.async_get("b") == first
        await asyncio.wait_for(store.async_wait_for_revision(first_revision), 10)
        await asyncio.wait_for(store.async_flush(), 10)
        await hass.async_block_till_done()
        expected = {"a": latest.as_storage_dict(), "b": first.as_storage_dict()}
        assert len(gate.requests) == 3
        assert gate.tasks == {writer}
        assert gate.submissions == gate.writes == [expected]
        assert store._submitted_revision == final_revision
    assert await _readback(hass) == expected


async def test_bounded_prestart_cancellation_wakes_barriers_and_retries(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No body entry means no I/O ambiguity and a safe next-checkpoint retry."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        gate.release.set()
        revision = store.async_schedule_save("a", first)
        writer = store._writer
        assert writer is not None
        # Eagerly enter two independent barriers without yielding to writer.
        waiters = [
            hass.async_create_task(
                store.async_wait_for_revision(revision), eager_start=True
            )
            for _ in range(2)
        ]
        assert all(not waiter.done() for waiter in waiters)
        assert writer.cancel("cancel before writer starts")
        for waiter in waiters:
            with pytest.raises(
                SnapshotWriteError, match="Snapshot writer failed"
            ) as err:
                await asyncio.wait_for(waiter, timeout=10)
            assert isinstance(err.value.__cause__, asyncio.CancelledError)
        assert writer.cancelled()
        assert not store._writer_cancelled
        assert store._submitted_revision == 0
        assert await store.async_get("a") == first
        assert gate.submissions == gate.writes == []
        with pytest.raises(SnapshotWriteError):
            await asyncio.wait_for(store.async_flush(), 10)
        await asyncio.wait_for(store.async_save("a", latest), 10)
        await hass.async_block_till_done()
        assert store._writer is not writer
        assert len(gate.submissions) == len(gate.writes) == 1
        assert store._submitted_revision == revision + 1
    assert await _readback(hass) == {"a": latest.as_storage_dict()}
    assert caplog.text.count("Runtime snapshot writer cancelled before start") == 1


@pytest.mark.parametrize("observe_by_barrier", [False, True])
async def test_bounded_prestart_cancel_replacement_before_done_callback(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    observe_by_barrier: bool,
) -> None:
    """A cancelled old task's delayed callback cannot poison its replacement."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        gate.release.set()
        revision = store.async_schedule_save("a", first)
        writer = store._writer
        assert writer is not None
        writer.cancel()
        # The task becomes cancelled before its scheduled callbacks run.
        await asyncio.sleep(0)
        assert writer.cancelled()
        assert store._write_error is None
        assert gate.submissions == []
        if observe_by_barrier:
            # This await must not suspend waiting for a callback that
            # has not yet run: the already-done task is observable now.
            with pytest.raises(SnapshotWriteError) as err:
                await store.async_wait_for_revision(revision)
            assert isinstance(err.value.__cause__, asyncio.CancelledError)
        next_revision = store.async_schedule_save("a", latest)
        replacement = store._writer
        assert replacement is not None and replacement is not writer
        assert next_revision == revision + 1
        await asyncio.wait_for(store.async_wait_for_revision(next_revision), 10)
        await hass.async_block_till_done()
        assert not store._writer_cancelled
        assert store._write_error is None
        assert gate.tasks == {replacement}
        assert gate.submissions == gate.writes == [{"a": latest.as_storage_dict()}]
    assert caplog.text.count("Runtime snapshot writer cancelled before start") == 1


async def test_bounded_stop_listener_reports_unexpected_submission_failure(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Actual STOP logs typed failure; explicit lifecycle still receives it."""
    entry = await _entry(hass, "stop_failure")
    runtime = entry.runtime_data
    store = runtime.state_store
    original_save = Store.async_save
    failure = LookupError("synthetic submission failure")
    calls = 0

    async def fail(instance, data):
        nonlocal calls
        if instance is store._store:
            calls += 1
            raise failure
        await original_save(instance, data)

    with monkeypatch.context() as probe:
        probe.setattr(Store, "async_save", fail)
        await asyncio.wait_for(hass.async_stop(force=True), 10)
        assert hass.state is CoreState.stopped
        assert calls == 1
        assert store._write_error is failure
        assert runtime._stop_revision is not None
        assert store._submitted_revision < runtime._stop_revision
        with pytest.raises(SnapshotWriteError) as err:
            await runtime.async_stop()
        assert err.value.__cause__ is failure
        assert calls == 1
    assert "Runtime snapshot final checkpoint failed during shutdown" in caplog.text
    assert not store._writer_cancelled


async def test_bounded_stop_listener_cancellation_remains_transparent(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """STOP does not catch CancelledError or take ownership of shared writer."""
    entry = await _entry(hass, "stop_cancel")
    runtime = entry.runtime_data
    store = runtime.state_store
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        listener = asyncio.create_task(runtime._async_handle_stop(None))
        try:
            await asyncio.wait_for(gate.first.wait(), 10)
            writer = store._writer
            assert writer is not None and not writer.done()
            listener.cancel()
            with pytest.raises(asyncio.CancelledError):
                await listener
            assert not writer.cancelled()
        finally:
            gate.release.set()
            await hass.async_block_till_done()
        await asyncio.wait_for(store.async_flush(), 10)
        assert store._submitted_revision == runtime._stop_revision
        assert not store._writer_cancelled
        assert len(gate.writes) == 1


async def test_bounded_stop_listener_does_not_catch_unrelated_error(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the typed revision failure is handled at the STOP boundary."""
    entry = await _entry(hass, "stop_error")
    runtime = entry.runtime_data
    failure = RuntimeError("unrelated lifecycle failure")

    async def fail(_runtime):
        raise failure

    with monkeypatch.context() as probe:
        probe.setattr(LaundryMonitorRuntime, "async_stop", fail)
        with pytest.raises(RuntimeError, match="unrelated lifecycle failure") as err:
            await runtime._async_handle_stop(None)
        assert err.value is failure


@pytest.mark.parametrize("keep_other", [False, True])
async def test_orphan_cleanup_on_core_activation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    keep_other: bool,
) -> None:
    """Prune only absent entries, including after last-entry reactivation."""
    raw = _snapshot().as_storage_dict()
    payload = {"deleted-entry": raw}
    retained = {}
    if keep_other:
        for disabled in (None, ConfigEntryDisabler.USER):
            entry = MockConfigEntry(domain=DOMAIN, disabled_by=disabled)
            entry.add_to_hass(hass)
            # Preserve even fields not understood by the snapshot decoder.
            retained[entry.entry_id] = {**raw, "unknown_field": "retained"}
        payload.update(retained)
    await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_save(payload)

    active = await _entry(hass, "reactivated")
    store = active.runtime_data.state_store
    await store.async_flush()
    persisted = await _readback(hass)
    assert set(persisted) == {*retained, active.entry_id}
    for entry_id, expected in retained.items():
        assert persisted[entry_id] == expected
    assert await store.async_get("deleted-entry") is None
    assert persisted[active.entry_id]["cycle_state"] == "running"


async def test_orphan_cleanup_noop_without_orphans(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uninitialized or clean store must not publish a cleanup revision."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    store = LaundryStateStore(hass)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        gate.release.set()
        store.async_prune_orphans()
        assert store._revision == 0
        assert store._writer is None
        await store.async_save(entry.entry_id, _snapshot())
        revision = store._revision
        store.async_prune_orphans()
        await store.async_flush()
        assert store._revision == revision
        assert len(gate.submissions) == len(gate.writes) == 1


async def test_orphan_cleanup_coalesces_with_inflight_checkpoint(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup cannot race a separate Store or discard the latest live data."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_save("deleted-entry", first)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        try:
            revision = store.async_schedule_save(entry.entry_id, first)
            await asyncio.wait_for(gate.first.wait(), 10)
            store.async_prune_orphans()
            assert store._revision == revision + 1
            store.async_prune_orphans()
            assert store._revision == revision + 1
            latest_revision = store.async_schedule_save(entry.entry_id, latest)
            assert len(gate.submissions) == 1
        finally:
            gate.release.set()
            await hass.async_block_till_done()
        await store.async_wait_for_revision(latest_revision)
        assert len(gate.tasks) == 1
        assert len(gate.submissions) == len(gate.writes) == 2
        assert gate.writes[-1] == {entry.entry_id: latest.as_storage_dict()}
    assert await _readback(hass) == {entry.entry_id: latest.as_storage_dict()}


@pytest.mark.parametrize("native", [False, True], ids=["adapter", "native"])
async def test_orphan_cleanup_during_uncertain_io_is_fail_closed(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    native: bool,
) -> None:
    """Registry cleanup cannot restart an in-body cancelled writer."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    with monkeypatch.context() as probe:
        gate = ExecutorWriteGate(
            probe, store, tmp_path / "snapshot.json", native=native
        )
        try:
            revision = store.async_schedule_save("deleted-entry", first)
            await asyncio.wait_for(gate.started.wait(), 10)
            writer = store._writer
            assert writer is not None
            writer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await writer
            assert not gate.finished.is_set()
            store.async_prune_orphans()
            assert store._revision == revision + 1
            assert await store.async_get("deleted-entry") is None
            with pytest.raises(SnapshotWriteError):
                await store.async_flush()
            assert store._writer is writer
            assert len(gate.submissions) == 1
        finally:
            await gate.drain()
            await hass.async_block_till_done()
        assert await gate.read() == {"deleted-entry": first.as_storage_dict()}
        # Even observed worker completion is not a public Store guarantee
        # available to production code. The same store remains fail-closed.
        with pytest.raises(SnapshotWriteError):
            await store.async_flush()
        assert len(gate.submissions) == 1


async def test_orphan_last_entry_handled_failure_then_reactivation(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A swallowed Store error can leave the last snapshot on disk."""
    entry = await _entry(hass, "last_entry")
    store = entry.runtime_data.state_store
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    before = await _readback(hass)
    original_write = Store._async_write_data

    async def fail(instance, data):
        if instance is store._store:
            raise WriteError("synthetic orphan removal failure")
        await original_write(instance, data)

    with monkeypatch.context() as probe:
        probe.setattr(Store, "_async_write_data", fail)
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.config_entries.async_get_entry(entry.entry_id) is None
        assert await store.async_get(entry.entry_id) is None
        assert await _readback(hass) == before

    # Model fresh integration activation after all old I/O is known done.
    # This fixture does not simulate process exit or physical durability.
    assert not hass.config_entries.async_entries(DOMAIN)
    hass.data.pop(DATA_STATE_STORE)
    active = await _entry(hass, "new_entry")
    await active.runtime_data.state_store.async_flush()
    assert set(await _readback(hass)) == {active.entry_id}


class WriterCreationProbe:
    """Count writer coroutine creation independently of Store-calling tasks."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, store: LaundryStateStore
    ) -> None:
        self.created = 0
        original = LaundryStateStore._async_write_pending

        def create(instance):
            # A synchronous wrapper observes construction, before HA creates
            # the task or the coroutine can execute (or be cancelled).
            if instance is store:
                self.created += 1
            return original(instance)

        monkeypatch.setattr(LaundryStateStore, "_async_write_pending", create)


async def test_final_idle_reports_and_stop_checkpoint(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Idle electrical reports cost no saves; STOP still checkpoints once."""
    power = "sensor.idle_pressure_power"
    current = "sensor.idle_pressure_current"
    hass.states.async_set(power, "0.3")
    hass.states.async_set(current, "0.0")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_NAME: "Idle pressure probe",
            CONF_POWER_SENSOR: power,
            CONF_CURRENT_SENSOR: current,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    store = runtime.state_store
    assert runtime.cycle_state is LaundryCycleState.IDLE
    revision = store._revision
    with monkeypatch.context() as probe:
        creations = WriterCreationProbe(probe, store)
        gate = WriteGate(probe, store)
        gate.release.set()
        for index in range(120):
            hass.states.async_set(power, str(0.3 + 0.1 * (index % 2)))
            hass.states.async_set(current, "0.0")
        await hass.async_block_till_done()
        assert runtime.cycle_state is LaundryCycleState.IDLE
        assert store._revision == revision
        assert gate.requests == gate.submissions == gate.writes == []
        assert not gate.tasks
        assert creations.created == 0

        await asyncio.wait_for(hass.async_stop(force=True), timeout=10)
        assert hass.state is CoreState.stopped
        assert runtime._stopping
        assert runtime._remove_source_listener is None
        assert runtime._remove_source_report_listener is None
        assert runtime._remove_stop_listener is None
        assert runtime._stop_revision == revision + 1
        assert store._submitted_revision == revision + 1
        assert creations.created == 1
        assert len(gate.requests) == len(gate.tasks) == 1
        assert len(gate.submissions) == len(gate.writes) == 1
        assert all(task.done() for task in gate.tasks)
        expected = {entry.entry_id: gate.requests[0][1]}
        assert expected[entry.entry_id]["cycle_state"] == "idle"
        assert gate.submissions == gate.writes == [expected]
        assert await _readback(hass) == expected

        # A late explicit STOP is an already satisfied barrier, not a save.
        await runtime.async_stop()
        runtime._schedule_snapshot_save()
        assert store._revision == revision + 1
        assert creations.created == 1
        assert len(gate.submissions) == 1


async def test_final_same_turn_64_checkpoints(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin the reviewed same-turn differential at the 64-request scale."""
    store = LaundryStateStore(hass)
    await store.async_load()
    first = _snapshot()
    expected = {}
    with monkeypatch.context() as probe:
        creations = WriterCreationProbe(probe, store)
        gate = WriteGate(probe, store)
        gate.release.set()
        for index in range(64):
            entry_id = "a" if index % 2 == 0 else "b"
            snapshot = replace(first, last_transition_reason=f"checkpoint_{index}")
            expected[entry_id] = snapshot.as_storage_dict()
            revision = store.async_schedule_save(entry_id, snapshot)
        assert revision == 64
        assert len(gate.requests) == 64
        assert gate.submissions == gate.writes == []
        assert store._data == expected
        created_before_yield = creations.created
        await asyncio.wait_for(store.async_wait_for_revision(revision), timeout=10)
        await hass.async_block_till_done()
        assert store._submitted_revision == revision
        assert created_before_yield == creations.created == 1
        assert len(gate.tasks) == 1
        assert all(task.done() for task in gate.tasks)
        assert gate.submissions == gate.writes == [expected]
    assert await _readback(hass) == expected


@pytest.mark.parametrize("native", [False, True], ids=["adapter", "native"])
@pytest.mark.parametrize("mode", ["stop-created", "in-flight", "timeout"])
async def test_final_multi_entry_core_stop(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    mode: str,
    native: bool,
) -> None:
    """Actual Core STOP shares one writer and preserves each entry's evidence."""
    stop_tasks = []
    original_stop = LaundryMonitorRuntime._async_handle_stop

    async def observe_stop(runtime, event):
        task = asyncio.current_task()
        assert task is not None
        stop_tasks.append(task)
        await original_stop(runtime, event)

    with monkeypatch.context() as observe:
        observe.setattr(LaundryMonitorRuntime, "_async_handle_stop", observe_stop)
        a = await _entry(hass, "final_a", heating=True)
        b = await _entry(hass, "final_b")
        retained = await _entry(hass, "final_retained")
    assert await hass.config_entries.async_unload(retained.entry_id)
    await hass.async_block_till_done()
    ra, rb = a.runtime_data, b.runtime_data
    store = ra.state_store
    assert rb.state_store is store
    retained_raw = (await _readback(hass))[retained.entry_id]

    # Establish real detector evidence before measuring shutdown.
    now = dt_util.utcnow()
    with monkeypatch.context() as clock:
        clock.setattr(dt_util, "utcnow", lambda: now)
        hass.states.async_set("sensor.final_a_power", "1200")
        await hass.async_block_till_done()
        now += timedelta(seconds=1)
        ra._async_cycle_statistics_tick(now)
        await hass.async_block_till_done()
        hass.states.async_set("sensor.final_a_power", "45")
        await hass.async_block_till_done()
    _edge(hass, "final_b")
    await hass.async_block_till_done()
    assert (await _readback(hass))[a.entry_id]["heating_detected"] is True

    stop_created = mode == "stop-created"
    timeout = mode == "timeout"
    if stop_created:
        _edge(hass, "final_a")
        rb.async_mark_unloaded()
        await hass.async_block_till_done()
    with monkeypatch.context() as probe:
        creations = WriterCreationProbe(probe, store)
        gate = ExecutorWriteGate(
            probe, store, tmp_path / "multi-entry.json", native=native
        )
        probe.setattr(ha_core, "STOP_STAGE_SHUTDOWN_TIMEOUT", 0.2 if timeout else 2)
        probe.setattr(
            ha_core, "FINAL_WRITE_STAGE_SHUTDOWN_TIMEOUT", 0.2 if timeout else 2
        )
        submissions = []
        tasks = set()
        original_save = Store.async_save

        async def save(instance, data):
            if instance is store._store:
                task = asyncio.current_task()
                assert task is not None
                tasks.add(task)
                submissions.append(deepcopy(data))
            await original_save(instance, data)

        probe.setattr(Store, "async_save", save)
        final_write_seen = False

        async def on_stop(_event):
            if mode == "in-flight":
                async with asyncio.timeout(10):
                    while ra._stop_revision is None or rb._stop_revision is None:
                        await asyncio.sleep(0)
                assert len(submissions) == 1
                gate.release.set()

        async def on_final_write(_event):
            nonlocal final_write_seen
            final_write_seen = True
            if stop_created:
                await asyncio.wait_for(gate.started.wait(), timeout=10)
                gate.release.set()
            else:
                assert not gate.futures[0].cancelled()

        try:
            if not stop_created:
                _edge(hass, "final_a")
                await asyncio.wait_for(gate.started.wait(), timeout=10)
                assert gate.background == [False]
                rb.async_mark_unloaded()
                writer = store._writer
                assert writer is not None and not writer.done()
                assert writer in hass._tasks
            else:
                assert store._writer is not None and store._writer.done()
            created_before_stop = creations.created
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_stop)
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, on_final_write)
            await asyncio.wait_for(hass.async_stop(force=True), timeout=10)

            assert hass.state is CoreState.stopped
            assert final_write_seen
            assert len(stop_tasks) == 2
            assert all(task.done() for task in stop_tasks)
            await asyncio.gather(*stop_tasks)
            for runtime in (ra, rb):
                assert runtime._stopping
                assert runtime._remove_source_listener is None
                assert runtime._remove_source_report_listener is None
                assert runtime._remove_stop_listener is None
                assert runtime._stop_revision is not None

            assert ra._stop_revision != rb._stop_revision
            assert store._revision == max(ra._stop_revision, rb._stop_revision)
            latest = deepcopy(store._data)
            assert set(latest) == {a.entry_id, b.entry_id, retained.entry_id}
            assert latest[retained.entry_id] == retained_raw
            assert latest[a.entry_id]["heating_detected"] is True
            assert latest[a.entry_id]["heating_detected_at"] is not None
            assert len(latest[a.entry_id]["spin_evidence_timestamps"]) == 1
            assert len(latest[b.entry_id]["spin_evidence_timestamps"]) == 1
            assert latest[b.entry_id]["laundry_present"] is False
            writer = store._writer
            assert writer is not None and writer.done()
            assert created_before_stop == (0 if stop_created else 1)
            assert creations.created == 1
            assert len(tasks) == 1
            assert all(task.done() for task in tasks)
            if timeout:
                assert writer.cancelled()
                assert store._writer_cancelled
                assert gate.futures[0].cancelled()
                assert not gate.finished.is_set()
                assert len(submissions) == len(gate.submissions) == 1
                assert store._submitted_revision < min(
                    ra._stop_revision, rb._stop_revision
                )
                for runtime in (ra, rb):
                    with pytest.raises(SnapshotWriteError):
                        await runtime.async_stop()
            else:
                assert not writer.cancelled()
                assert not store._writer_cancelled
                assert store._submitted_revision == store._revision
                assert gate.finished.is_set()
                expected_submissions = 1 if stop_created else 2
                assert len(submissions) == len(gate.submissions) == expected_submissions
                assert gate.background == (
                    [True] if stop_created else [False, True]
                )
                assert gate.dispatch_states[-1] is CoreState.final_write
                assert await gate.read() == latest
                for runtime in (ra, rb):
                    await runtime.async_stop()
            # Late runtime calls cannot publish after quiescence.
            revision = store._revision
            ra._schedule_snapshot_save()
            rb._schedule_snapshot_save()
            assert store._revision == revision
            assert creations.created == 1
        finally:
            await gate.drain()
            if stop_tasks:
                await asyncio.wait_for(
                    asyncio.gather(*stop_tasks, return_exceptions=True), timeout=10
                )
        assert await gate.read() == gate.submissions[-1]
        assert gate.submissions[-1][retained.entry_id] == retained_raw
        if timeout:
            # The failed final revision is newer than the late worker's file.
            assert gate.submissions[-1][b.entry_id]["laundry_present"] is True
            assert store._data[b.entry_id]["laundry_present"] is False

    assert ("Timed out waiting for integrations to stop" in caplog.text) is timeout
    assert ("Timed out waiting for final writes to complete" in caplog.text) is timeout
    stop_errors = caplog.text.count(
        "Runtime snapshot final checkpoint failed during shutdown"
    )
    assert stop_errors == (2 if timeout else 0)
