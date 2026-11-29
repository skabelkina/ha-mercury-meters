"""Diagnostics support for the Mercury Power Meters integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from . import MercuryConfigEntry
from .const import CONF_SERIAL_NUMBER, CONF_SERIAL_PORT, DOMAIN
from .coordinator import MercuryCoordinator

TO_REDACT = {
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SERIAL_NUMBER,
    CONF_SERIAL_PORT,
    "title",
    "unique_id",
}


def _coordinator_diagnostics(coordinator: MercuryCoordinator) -> dict[str, Any]:
    """Serialize diagnostics for a single meter coordinator."""
    info = coordinator.device_info_data
    return {
        "name": coordinator.subentry.title,
        "model": coordinator.spec.model.value,
        "protocol": coordinator.spec.protocol.value,
        "phases": coordinator.spec.phases,
        "address": coordinator.client.address,
        "tariffs": coordinator.client.tariffs,
        "last_update_success": coordinator.last_update_success,
        "device_info": asdict(info) if info is not None else None,
        "data": dict(coordinator.data) if coordinator.data is not None else None,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: MercuryConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a Mercury config entry."""
    del hass
    return async_redact_data(
        {
            "entry": {
                "title": entry.title,
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "subentries": [
                    subentry.as_dict() for subentry in entry.subentries.values()
                ],
            },
            "meters": {
                subentry_id: _coordinator_diagnostics(coordinator)
                for subentry_id, coordinator in entry.runtime_data.coordinators.items()
            },
        },
        TO_REDACT,
    )


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: MercuryConfigEntry,
    device: DeviceEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a single Mercury meter device."""
    del hass
    for coordinator in entry.runtime_data.coordinators.values():
        if (DOMAIN, coordinator.device_identifier) in device.identifiers:
            return async_redact_data(_coordinator_diagnostics(coordinator), TO_REDACT)
    return {}
