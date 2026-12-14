"""Test Laundry Monitor setup and unloading."""

import asyncio
from typing import get_type_hints

import pytest

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from custom_components.laundry_monitor.const import (
    CONF_DOOR_SENSOR,
    CONF_POWER_SENSOR,
    CONF_TRACK_LAUNDRY,
    CONF_VIBRATION_SENSOR,
    DOMAIN,
    LaundryCycleState,
)
from custom_components.laundry_monitor.repairs import LaundryMonitorRepairs
from custom_components.laundry_monitor.runtime import LaundryMonitorRuntime
from custom_components.laundry_monitor.storage import (
    STORAGE_KEY,
    STORAGE_VERSION,
    RuntimeSnapshot,
)

from ._ha_compat import MockConfigEntry


def test_integration_modules_can_be_imported() -> None:
    """Test that integration modules can be imported."""
    from custom_components.laundry_monitor import async_setup_entry
    from custom_components.laundry_monitor.binary_sensor import (
        LaundryMonitorBinarySensor,
    )
    from custom_components.laundry_monitor.button import (
        LaundryMonitorMarkUnloadedButton,
    )
    from custom_components.laundry_monitor.config_flow import (
        LaundryMonitorConfigFlow,
    )
    from custom_components.laundry_monitor.runtime import LaundryMonitorRuntime
    from custom_components.laundry_monitor.sensor import LaundryMonitorSensor

    assert async_setup_entry is not None
    assert LaundryMonitorConfigFlow is not None
    assert LaundryMonitorRuntime is not None
    assert LaundryMonitorSensor is not None
    assert LaundryMonitorBinarySensor is not None
    assert LaundryMonitorMarkUnloadedButton is not None


def test_config_entry_alias_is_shared() -> None:
    """All typed entry points use the canonical runtime-data alias."""
    from custom_components import laundry_monitor
    from custom_components.laundry_monitor import (
        binary_sensor,
        button,
        diagnostics,
        sensor,
    )
    from custom_components.laundry_monitor.runtime import LaundryMonitorRuntime

    alias = laundry_monitor.LaundryMonitorConfigEntry
    assert alias.__value__ == ConfigEntry[LaundryMonitorRuntime]
    for module in (binary_sensor, button, diagnostics, sensor):
        assert module.LaundryMonitorConfigEntry is alias

    for handler in (
        laundry_monitor.async_setup_entry,
        laundry_monitor.async_unload_entry,
        laundry_monitor.async_remove_entry,
        binary_sensor.async_setup_entry,
        button.async_setup_entry,
        sensor.async_setup_entry,
        diagnostics.async_get_config_entry_diagnostics,
        diagnostics.async_get_device_diagnostics,
    ):
        assert get_type_hints(handler)["entry"] is alias


async def test_setup_and_unload_entry(
    hass: HomeAssistant,
    enable_custom_integrations: None,
) -> None:
    """Test that a config entry and all platforms load and unload."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Washing Machine",
        data={
            CONF_NAME: "Washing Machine",
            CONF_POWER_SENSOR: "sensor.washing_machine_power",
            CONF_DOOR_SENSOR: "binary_sensor.washing_machine_door",
            CONF_VIBRATION_SENSOR: "binary_sensor.washing_machine_vibration",
            CONF_TRACK_LAUNDRY: False,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize("during_restore", [False, True])
async def test_interrupted_runtime_start_fails_core_setup(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    monkeypatch: pytest.MonkeyPatch,
    during_restore: bool,
) -> None:
    """An incomplete runtime must not be reported as a loaded config entry."""
    power = "sensor.interrupted_start_power"
    hass.states.async_set(power, "45")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Interrupted startup",
        data={CONF_NAME: "Interrupted startup", CONF_POWER_SENSOR: power},
    )
    entry.add_to_hass(hass)
    now = dt_util.utcnow()
    snapshot = RuntimeSnapshot(
        cycle_state=LaundryCycleState.RUNNING,
        last_transition_reason="test_running",
        last_state_change=now,
        cycle_started_at=now,
        laundry_present=True,
    )
    payload = {entry.entry_id: snapshot.as_storage_dict()}
    await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_save(payload)

    waiting = asyncio.Event()
    release = asyncio.Event()
    runtimes = []
    forwarded = []
    repairs_started = []
    original_start = LaundryMonitorRuntime.async_start
    original_restore = LaundryMonitorRuntime._async_restore_snapshot
    original_forward = type(hass.config_entries).async_forward_entry_setups
    original_repairs_start = LaundryMonitorRepairs.async_start

    async def start(runtime):
        if runtime.entry is entry:
            runtimes.append(runtime)
            if not during_restore:
                runtime.async_quiesce()
        return await original_start(runtime)

    async def restore(runtime):
        if runtime.entry is entry:
            waiting.set()
            await release.wait()
        await original_restore(runtime)

    async def forward(manager, config_entry, platforms):
        if config_entry is entry:
            forwarded.append(config_entry)
        await original_forward(manager, config_entry, platforms)

    def start_repairs(repairs):
        if repairs._entry is entry:
            repairs_started.append(repairs)
        original_repairs_start(repairs)

    with monkeypatch.context() as probe:
        probe.setattr(LaundryMonitorRuntime, "async_start", start)
        probe.setattr(LaundryMonitorRuntime, "_async_restore_snapshot", restore)
        probe.setattr(type(hass.config_entries), "async_forward_entry_setups", forward)
        probe.setattr(LaundryMonitorRepairs, "async_start", start_repairs)
        setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
        try:
            if during_restore:
                await asyncio.wait_for(waiting.wait(), timeout=10)
                runtimes[0].async_quiesce()
        finally:
            release.set()
            result = await asyncio.wait_for(setup, timeout=10)
            await hass.async_block_till_done()

        assert result is False
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert len(runtimes) == 1
        stopped = runtimes[0]
        assert stopped._stopping
        assert not stopped._started
        assert stopped._remove_source_listener is None
        assert stopped._remove_source_report_listener is None
        assert stopped._remove_stop_listener is None
        assert stopped._stop_revision is None
        assert stopped.state_store._revision == 0
        assert forwarded == []
        assert repairs_started == []
        stored = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
        assert stored == payload

    # An explicit reload creates a fresh runtime and restores the snapshot.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not stopped
    assert entry.runtime_data._started
    assert not entry.runtime_data._stopping
    assert entry.runtime_data.cycle_state is LaundryCycleState.RUNNING
    assert entry.runtime_data.cycle_started_at == now
    assert entry.runtime_data.laundry_present
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
