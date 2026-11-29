"""Tests for Mercury Power Meters config entry and device diagnostics."""

from __future__ import annotations

from unittest.mock import AsyncMock

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.mercury_meters.const import DOMAIN
from custom_components.mercury_meters.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)
from tests.conftest import make_tcp_entry


async def test_config_entry_and_device_diagnostics_redact_sensitive_fields(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    entry = make_tcp_entry(host="192.168.1.50", port=4001)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, entry)

    assert diag["entry"]["title"] == REDACTED
    assert diag["entry"]["unique_id"] == REDACTED
    assert diag["entry"]["data"]["host"] == REDACTED
    assert diag["entry"]["data"]["port"] == 4001

    subentry_diag = diag["entry"]["subentries"][0]
    assert subentry_diag["title"] == REDACTED
    assert subentry_diag["unique_id"] == REDACTED
    assert subentry_diag["data"]["password"] == REDACTED
    assert subentry_diag["data"]["serial_number"] == REDACTED

    meter_diag = next(iter(diag["meters"].values()))
    assert meter_diag["model"] == "mercury_236"
    assert meter_diag["protocol"] == "v2"
    assert meter_diag["phases"] == 3
    assert meter_diag["device_info"]["serial_number"] == REDACTED
    assert meter_diag["device_info"]["firmware_version"] == "9.2.1"
    assert meter_diag["data"]["voltage_l1"] == 230.15

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "23601234"), entry.entry_id
    )
    assert device is not None
    dev_diag = await async_get_device_diagnostics(hass, entry, device)
    assert dev_diag["device_info"]["serial_number"] == REDACTED
    assert dev_diag["data"]["energy_total"] == 1245.678
