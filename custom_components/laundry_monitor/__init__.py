"""The Laundry Monitor integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError

from .const import DOMAIN, PLATFORMS
from .repairs import LaundryMonitorRepairs
from .runtime import LaundryMonitorRuntime
from .storage import LaundryStateStore

type LaundryMonitorConfigEntry = ConfigEntry[LaundryMonitorRuntime]

_PLATFORM_ENUMS = tuple(Platform(platform) for platform in PLATFORMS)
DATA_STATE_STORE = f"{DOMAIN}_state_store"


def _get_state_store(hass: HomeAssistant) -> LaundryStateStore:
    """Return the shared Laundry Monitor state store."""
    store = hass.data.get(DATA_STATE_STORE)

    if store is None:
        store = LaundryStateStore(hass)
        hass.data[DATA_STATE_STORE] = store

    return store


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
) -> bool:
    """Set up Laundry Monitor from a config entry."""
    runtime = LaundryMonitorRuntime(
        hass=hass,
        entry=entry,
        state_store=_get_state_store(hass),
    )
    entry.runtime_data = runtime

    entry.async_on_unload(runtime.async_quiesce)
    if not await runtime.async_start():
        raise ConfigEntryError("Laundry Monitor runtime startup was interrupted")
    # A previous removal can leave an orphan on disk even though Core
    # deleted its config entry. Reconcile only after successful recovery,
    # using the full registry and the existing shared writer.
    runtime.state_store.async_prune_orphans()
    await hass.config_entries.async_forward_entry_setups(
        entry,
        _PLATFORM_ENUMS,
    )

    repairs = LaundryMonitorRepairs(hass, entry)
    repairs.async_start()
    entry.async_on_unload(repairs.async_stop)
    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
) -> bool:
    """Unload a Laundry Monitor config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        _PLATFORM_ENUMS,
    )

    if unload_ok:
        await entry.runtime_data.async_stop()

    return unload_ok


async def async_remove_entry(
    hass: HomeAssistant,
    entry: LaundryMonitorConfigEntry,
) -> None:
    """Remove persisted data for a deleted config entry."""
    # A failed platform unload can leave runtime_data alive. Stop its
    # checkpoint producers before removing the shared mapping entry.
    if (runtime := getattr(entry, "runtime_data", None)) is not None:
        runtime.async_retire()
    store = _get_state_store(hass)
    await store.async_remove(entry.entry_id)
