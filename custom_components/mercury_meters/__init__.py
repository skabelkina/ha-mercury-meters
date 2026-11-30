"""Mercury Power Meters integration for Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_PASSWORD, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .client import create_meter_client
from .const import (
    CONF_MODEL,
    CONF_PASSWORD_ENCODING,
    CONF_TARIFFS,
    DEFAULT_TARIFFS,
    DOMAIN,
    PLATFORMS,
    SUBENTRY_TYPE_METER,
)
from .coordinator import MercuryCoordinator
from .transport import MercuryTransport

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class MercuryRuntimeData:
    """Runtime data stored on a Mercury config entry."""

    transport: MercuryTransport
    coordinators: dict[str, MercuryCoordinator]
    reload_signature: tuple[Any, ...]


type MercuryConfigEntry = ConfigEntry[MercuryRuntimeData]


def _entry_reload_signature(entry: MercuryConfigEntry) -> tuple[Any, ...]:
    """Build a signature of bus and meter settings that require a full reload.

    Changes solely to ``CONF_TARIFF_OFFSETS`` are applied live in memory and
    persisted without disconnecting the RS-485 bus.
    """
    meters = tuple(
        sorted(
            (
                sub_id,
                sub.title,
                sub.unique_id,
                sub.data.get(CONF_MODEL),
                sub.data.get(CONF_ADDRESS),
                sub.data.get(CONF_TARIFFS, DEFAULT_TARIFFS),
                sub.data.get(CONF_PASSWORD),
                sub.data.get(CONF_PASSWORD_ENCODING),
            )
            for sub_id, sub in entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_METER
        )
    )
    return (tuple(sorted(entry.data.items())), meters)


async def async_setup_entry(hass: HomeAssistant, entry: MercuryConfigEntry) -> bool:
    """Set up Mercury Power Meters from a config entry and its meter subentries."""
    transport = MercuryTransport.from_config(entry.data)
    coordinators: dict[str, MercuryCoordinator] = {}

    meter_subentries = [
        sub
        for sub in entry.subentries.values()
        if sub.subentry_type == SUBENTRY_TYPE_METER
    ]

    succeeded = 0
    last_not_ready: ConfigEntryNotReady | None = None

    try:
        for subentry in meter_subentries:
            client = create_meter_client(transport, subentry.data)
            coordinator = MercuryCoordinator(
                hass=hass,
                config_entry=entry,
                subentry=subentry,
                client=client,
            )
            try:
                await coordinator.async_config_entry_first_refresh()
            except ConfigEntryAuthFailed:
                raise
            except ConfigEntryNotReady as err:
                last_not_ready = err
                _LOGGER.warning(
                    "%s meter '%s' (address %d) is currently unreachable: %s",
                    client.spec.model_name,
                    subentry.title,
                    client.address,
                    err,
                )
            else:
                succeeded += 1
            coordinators[subentry.subentry_id] = coordinator
    except Exception:
        for coordinator in coordinators.values():
            await coordinator.async_shutdown()
        await transport.async_close()
        raise

    if meter_subentries and succeeded == 0 and last_not_ready is not None:
        for coordinator in coordinators.values():
            await coordinator.async_shutdown()
        await transport.async_close()
        raise last_not_ready

    entry.runtime_data = MercuryRuntimeData(
        transport=transport,
        coordinators=coordinators,
        reload_signature=_entry_reload_signature(entry),
    )

    async def _async_close_on_stop(_event: Event) -> None:
        await transport.async_close()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_close_on_stop)
    )
    entry.async_on_unload(entry.add_update_listener(async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_update_listener(hass: HomeAssistant, entry: MercuryConfigEntry) -> None:
    """Reload config entry when bus or structural meter settings change."""
    if entry.runtime_data.reload_signature == _entry_reload_signature(entry):
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: MercuryConfigEntry) -> bool:
    """Unload a Mercury Power Meters config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.transport.async_close()
    return unload_ok


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    entry: MercuryConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Allow removing a device if it no longer matches an active meter."""
    del hass
    active_ids = {
        (DOMAIN, coordinator.device_identifier)
        for coordinator in entry.runtime_data.coordinators.values()
    }
    return not (device_entry.identifiers & active_ids)
