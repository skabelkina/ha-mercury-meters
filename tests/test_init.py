"""Tests for Mercury Power Meters integration lifecycle (setup, multi-meter, unload)."""

from __future__ import annotations

from unittest.mock import AsyncMock

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.mercury_meters import async_remove_config_entry_device
from custom_components.mercury_meters.const import DOMAIN
from custom_components.mercury_meters.device_specs import MeterModel
from custom_components.mercury_meters.exceptions import (
    MercuryAuthError,
    MercuryConnectionError,
)
from custom_components.mercury_meters.protocol_common import DeviceInfoData, MeterData
from tests.conftest import make_meter_subentry, make_tcp_entry


async def test_setup_and_unload_mixed_v1_and_v2_bus(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_236,
                title="Main 3P",
                address=7,
                serial_number="23601234",
            ),
            make_meter_subentry(
                model=MeterModel.MERCURY_206,
                title="Garage 1P",
                address=12345678,
                serial_number="12345678",
            ),
        ]
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.runtime_data.coordinators) == 2

    assert hass.states.get("sensor.main_3p_voltage_l1").state == "230.15"  # type: ignore[union-attr]
    assert hass.states.get("sensor.garage_1p_voltage").state == "231.4"  # type: ignore[union-attr]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    mock_client_io["close"].assert_awaited_once()


async def test_setup_all_meters_unreachable_retries(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    mock_client_io["read_device_info"].side_effect = MercuryConnectionError("timeout")
    entry = make_tcp_entry()
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    mock_client_io["close"].assert_awaited_once()


async def test_setup_auth_error_triggers_reauth(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    mock_client_io["read_device_info"].side_effect = MercuryAuthError("bad password")
    entry = make_tcp_entry()
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR

    reauth_flows = [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["handler"] == DOMAIN and flow["context"].get("source") == "reauth"
    ]
    assert len(reauth_flows) == 1
    mock_client_io["close"].assert_awaited_once()


async def test_multi_meter_partial_offline_still_loads_healthy_meter(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
    sample_meter_data: MeterData,
) -> None:
    mock_client_io["read_device_info"].side_effect = [
        DeviceInfoData(
            network_address=1, serial_number="11111111", firmware_version="9.2.1"
        ),
        MercuryConnectionError("meter 2 offline"),
    ]
    mock_client_io["poll"].return_value = sample_meter_data

    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(title="Meter 1", address=1, serial_number="11111111"),
            make_meter_subentry(title="Meter 2", address=2, serial_number="22222222"),
        ]
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.runtime_data.coordinators) == 2

    state_m1 = hass.states.get("sensor.meter_1_voltage_l1")
    state_m2 = hass.states.get("sensor.meter_2_voltage_l1")
    assert state_m1 is not None
    assert state_m1.state == "230.15"
    assert state_m2 is not None
    assert state_m2.state == "unavailable"

    # When Meter 2 comes back online, metadata and sw_version recover lazily
    mock_client_io["read_device_info"].side_effect = None
    mock_client_io["read_device_info"].return_value = DeviceInfoData(
        network_address=2, serial_number="22222222", firmware_version="9.3.0"
    )
    meter2_id = next(
        sid for sid, sub in entry.subentries.items() if sub.title == "Meter 2"
    )
    await entry.runtime_data.coordinators[meter2_id].async_refresh()
    await hass.async_block_till_done()

    state_m2_recovered = hass.states.get("sensor.meter_2_voltage_l1")
    assert state_m2_recovered is not None
    assert state_m2_recovered.state == "230.15"

    dev_reg = dr.async_get(hass)
    meter2_dev = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "22222222"), entry.entry_id
    )
    assert meter2_dev is not None
    assert meter2_dev.sw_version == "9.3.0"


async def test_remove_subentry_cleans_up_device_and_entities(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    mock_client_io["read_device_info"].side_effect = [
        DeviceInfoData(
            network_address=1, serial_number="11111111", firmware_version="9.2.1"
        ),
        DeviceInfoData(
            network_address=2, serial_number="22222222", firmware_version="9.2.1"
        ),
        DeviceInfoData(
            network_address=1, serial_number="11111111", firmware_version="9.2.1"
        ),
    ]
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(title="Meter 1", address=1, serial_number="11111111"),
            make_meter_subentry(title="Meter 2", address=2, serial_number="22222222"),
        ]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    meter2_id = next(
        sid for sid, sub in entry.subentries.items() if sub.title == "Meter 2"
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    assert (
        dev_reg.async_get_device_by_identifier((DOMAIN, "22222222"), entry.entry_id)
        is not None
    )

    hass.config_entries.async_remove_subentry(entry, meter2_id)
    await hass.async_block_till_done()

    assert (
        dev_reg.async_get_device_by_identifier((DOMAIN, "22222222"), entry.entry_id)
        is None
    )
    assert er.async_entries_for_config_entry(ent_reg, entry.entry_id) != []
    assert all(
        e.config_subentry_id != meter2_id
        for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    )


async def test_stop_event_closes_transport_and_stale_device_removal(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    active_device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "23601234"), entry.entry_id
    )
    assert active_device is not None
    assert not await async_remove_config_entry_device(hass, entry, active_device)

    stale_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "stale-serial")},
        name="Old Meter",
    )
    assert await async_remove_config_entry_device(hass, entry, stale_device)

    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    mock_client_io["close"].assert_awaited_once()
