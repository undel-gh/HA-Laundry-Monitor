"""Characterize baseline Store concurrency and lifecycle (issue #39).

These probes deliberately use the existing Store protocol, not a candidate
writer. The gate retains the actual write lock after a completed dispatch.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta

import pytest
from homeassistant.const import (
    CONF_NAME,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from custom_components.laundry_monitor.const import (
    CONF_HEATING_CONFIRMATION,
    CONF_HEATING_POWER_THRESHOLD,
    CONF_POWER_SENSOR,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
    LaundryCycleState,
)
from custom_components.laundry_monitor.storage import (
    STORAGE_KEY,
    STORAGE_VERSION,
    LaundryStateStore,
    RuntimeSnapshot,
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
        self.submissions = []
        self.writes = []
        self.tasks = set()
        original_save = Store.async_save
        original_write = Store._async_write_data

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

        monkeypatch.setattr(Store, "async_save", save)
        monkeypatch.setattr(Store, "_async_write_data", write)

    async def wait_for_submissions(self, count: int) -> None:
        """Wait for real submissions without relying on disk speed."""
        async with asyncio.timeout(10):
            while len(self.submissions) < count:
                await asyncio.sleep(0)
        assert len(self.submissions) == count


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
async def test_baseline_concurrent_entries_lifecycle(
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
            await gate.wait_for_submissions(2)
            _edge(hass, "pressure_a")
            await gate.wait_for_submissions(3)
            runtime.async_mark_unloaded()
            await gate.wait_for_submissions(4)
            assert len(gate.writes) == 1
            assert len(gate.tasks) == 4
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
            await gate.wait_for_submissions(5)
            assert not lifecycle.done()
            assert len(gate.writes) == 1
            final = deepcopy(gate.submissions[-1])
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
            assert len(gate.submissions) == 5
            assert len(gate.writes) == 2
        else:
            assert hass.config_entries.async_get_entry(a.entry_id) is None
            assert a.entry_id not in payload
            assert len(gate.submissions) == 6
            assert len(gate.writes) == 3
            # A source report after removal cannot recreate the old snapshot.
            _edge(hass, "pressure_a")
            await hass.async_block_till_done()
            assert len(gate.submissions) == 6
            assert a.entry_id not in await _readback(hass)


def _snapshot() -> RuntimeSnapshot:
    now = dt_util.utcnow()
    return RuntimeSnapshot(
        cycle_state=LaundryCycleState.RUNNING,
        last_transition_reason="test_running",
        last_state_change=now,
        cycle_started_at=now,
        laundry_present=True,
    )


async def test_baseline_cancelled_waiter_retains_pending_data(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancellation of a lock waiter is not rollback of the pending slot."""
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
            await gate.wait_for_submissions(2)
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

        # No remaining waiter exists to dispatch that pending envelope.
        assert len(gate.writes) == 1
        assert (await _readback(hass))["a"] == first.as_storage_dict()
        # A subsequent save of another entry carries the shared latest mapping.
        await store.async_save("b", first)
        assert len(gate.writes) == 2
        assert await _readback(hass) == {
            "a": latest.as_storage_dict(),
            "b": first.as_storage_dict(),
        }


async def test_baseline_write_error_and_next_checkpoint(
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
async def test_baseline_stopping_final_write(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    in_flight: bool,
) -> None:
    """Exercise STOP-state/final-write path, not full Core shutdown."""
    store = LaundryStateStore(hass)
    first = _snapshot()
    latest = replace(first, laundry_present=False)
    await store.async_save("a", first)
    with monkeypatch.context() as probe:
        gate = WriteGate(probe, store)
        if not in_flight:
            gate.release.set()
        previous = hass.state
        task = None
        try:
            if in_flight:
                task = asyncio.create_task(store.async_save("a", first))
                await asyncio.wait_for(gate.first.wait(), timeout=10)
            hass.set_state(CoreState.stopping)
            await store.async_save("a", latest)
            await store.async_save("b", first)
            assert len(gate.writes) == int(in_flight)
            assert await store.async_get("a") == latest
            hass.set_state(CoreState.final_write)
            hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
            await asyncio.sleep(0)
            if in_flight:
                assert len(gate.writes) == 1
                assert not task.done()
        finally:
            gate.release.set()
            if task is not None:
                await asyncio.wait_for(task, timeout=10)
            await hass.async_block_till_done()
            hass.set_state(previous)

        expected = {"a": latest.as_storage_dict(), "b": first.as_storage_dict()}
        assert len(gate.writes) == 1 + int(in_flight)
        assert gate.writes[-1] == expected
        assert await _readback(hass) == expected


async def test_baseline_mixed_checkpoints(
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
        assert len(gate.submissions) == len(gate.writes) == 5
        assert gate.submissions == gate.writes
        assert (await _readback(hass))[entry.entry_id]["cycle_state"] == "idle"
