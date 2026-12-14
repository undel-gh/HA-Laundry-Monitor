"""Measure bounded snapshot task pressure against the accepted baseline.

The controlled gate holds the real HA Store write lock after its first
write dispatch. Counts distinguish runtime scheduling, integration saves,
HA Store calls and backend write dispatches. This is not a disk benchmark.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy

import pytest
from homeassistant.const import CONF_NAME, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from custom_components.laundry_monitor.const import (
    CONF_CURRENT_SENSOR,
    CONF_POWER_SENSOR,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
    LaundryCycleState,
)
from custom_components.laundry_monitor.runtime import LaundryMonitorRuntime
from custom_components.laundry_monitor.storage import (
    STORAGE_KEY,
    STORAGE_VERSION,
    LaundryStateStore,
)

from ._ha_compat import MockConfigEntry


@pytest.mark.parametrize(
    ("edges", "blocked"),
    [(3, False), (64, True)],
    ids=["representative-drained", "pathological-in-flight"],
)
async def test_bounded_snapshot_pressure(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    edges: int,
    blocked: bool,
) -> None:
    """Compare sparse checkpoints with a deterministic slow-store burst."""
    power = "sensor.pressure_power"
    current = "sensor.pressure_current"
    vibration = "binary_sensor.pressure_vibration"
    hass.states.async_set(power, "45")
    hass.states.async_set(current, "0.2")
    hass.states.async_set(vibration, STATE_OFF)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Synthetic pressure probe",
        data={
            CONF_NAME: "Synthetic pressure probe",
            CONF_POWER_SENSOR: power,
            CONF_CURRENT_SENSOR: current,
            CONF_VIBRATION_SENSOR: vibration,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime.async_set_cycle_state(LaundryCycleState.RUNNING, "test_running")
    await hass.async_block_till_done()
    integration_store = runtime.state_store
    ha_store = integration_store._store

    scheduled = 0
    store_calls = 0
    in_flight = 0
    peak_in_flight = 0
    peak_tasks = 0
    tasks = set()
    submitted = []
    writes = []
    first_written = asyncio.Event()
    all_started = asyncio.Event()
    release = asyncio.Event()
    original_schedule = LaundryMonitorRuntime._schedule_snapshot_save
    original_save = LaundryStateStore.async_schedule_save
    original_store_save = Store.async_save
    original_write = Store._async_write_data

    def schedule(self):
        nonlocal scheduled
        if self is runtime:
            scheduled += 1
        original_schedule(self)

    def save(self, entry_id, snapshot):
        if self is integration_store:
            submitted.append(snapshot.as_storage_dict())
            if len(submitted) == edges:
                all_started.set()
        return original_save(self, entry_id, snapshot)

    async def store_save(self, data):
        nonlocal store_calls, in_flight, peak_in_flight, peak_tasks
        if self is not ha_store:
            await original_store_save(self, data)
            return
        store_calls += 1
        task = asyncio.current_task()
        assert task is not None
        tasks.add(task)
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        peak_tasks = max(peak_tasks, sum(not item.done() for item in tasks))
        try:
            await original_store_save(self, data)
        finally:
            in_flight -= 1

    async def write(self, data):
        if self is not ha_store:
            await original_write(self, data)
            return
        # Freeze the observed envelope before the original serialization.
        writes.append(deepcopy(data["data"]))
        await original_write(self, data)
        if len(writes) == 1:
            first_written.set()
            if blocked:
                await release.wait()

    with monkeypatch.context() as probe:
        probe.setattr(LaundryMonitorRuntime, "_schedule_snapshot_save", schedule)
        probe.setattr(LaundryStateStore, "async_schedule_save", save)
        probe.setattr(Store, "async_save", store_save)
        probe.setattr(Store, "_async_write_data", write)

        # Real repeated and changed electrical reports refresh detectors but
        # do not schedule checkpoints while heating is unconfigured and the
        # cycle is immature. Drain to distinguish them from vibration writes.
        for index in range(120):
            hass.states.async_set(power, str(45 + index % 2))
            hass.states.async_set(current, "0.2")
        await hass.async_block_till_done()
        assert scheduled == store_calls == len(writes) == 0

        try:
            for index in range(edges):
                hass.states.async_set(vibration, STATE_OFF)
                hass.states.async_set(vibration, STATE_ON)
                if blocked:
                    # Let HA callbacks and save tasks run without draining
                    # the deliberately held writer.
                    if index == 0:
                        await asyncio.wait_for(first_written.wait(), timeout=10)
                    else:
                        await asyncio.sleep(0)
                else:
                    await hass.async_block_till_done()
            if blocked:
                await asyncio.wait_for(all_started.wait(), timeout=10)
                # All requests are captured while one writer remains active.
                # This is a scheduling/backlog metric, not a latency bound.
                await asyncio.sleep(0)
                assert first_written.is_set()
                assert store_calls == len(writes) == in_flight == 1
                assert len(tasks) == 1
                latest = await integration_store.async_get(entry.entry_id)
                assert latest is not None
                assert latest.as_storage_dict() == submitted[-1]
        finally:
            release.set()
            await hass.async_block_till_done()

        assert runtime.cycle_state is LaundryCycleState.RUNNING
        assert scheduled == len(submitted) == edges
        assert len(tasks) == (1 if blocked else edges)
        assert in_flight == 0
        assert all(task.done() for task in tasks)
        assert peak_in_flight == peak_tasks == 1
        assert store_calls == len(writes) == (2 if blocked else edges)
        assert writes[0][entry.entry_id] == submitted[0]
        assert writes[-1][entry.entry_id] == submitted[-1]
        evidence = submitted[-1]["spin_evidence_timestamps"]
        assert len(evidence) == edges
        assert evidence == sorted(evidence)
        assert len(set(evidence)) == edges
        stored = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
        assert stored is not None
        assert stored[entry.entry_id] == submitted[-1]

    print(
        f"SNAPSHOT_PRESSURE edges={edges} blocked={blocked} "
        f"schedule={scheduled} tasks={len(tasks)} "
        f"store_calls={store_calls} write_dispatches={len(writes)} "
        f"peak_in_flight={peak_in_flight} peak_tasks={peak_tasks}"
    )
