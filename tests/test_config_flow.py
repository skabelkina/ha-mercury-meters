"""Tests for Mercury config flow, reconfigure, reauth, and meter subentry flows."""

from __future__ import annotations

from unittest.mock import AsyncMock

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryNotReady

from custom_components.mercury_meters.config_flow import SELECTED_SUBENTRY
from custom_components.mercury_meters.const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONF_PASSWORD_ENCODING,
    CONF_SERIAL_NUMBER,
    CONF_SERIAL_PORT,
    CONF_TARIFFS,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DOMAIN,
    PASSWORD_ENCODING_ASCII,
    PASSWORD_ENCODING_HEX,
    SUBENTRY_TYPE_METER,
)
from custom_components.mercury_meters.device_specs import MeterModel
from custom_components.mercury_meters.exceptions import (
    MercuryAuthError,
    MercuryConnectionError,
)
from custom_components.mercury_meters.protocol_common import DeviceInfoData
from tests.conftest import make_meter_subentry, make_tcp_entry


async def test_user_tcp_flow_v2_with_validation(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"
    assert result["menu_options"] == [CONNECTION_TYPE_SERIAL, CONNECTION_TYPE_TCP]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_TCP}
    )
    assert result["step_id"] == CONNECTION_TYPE_TCP

    # Blank host rejected
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "   ", CONF_PORT: 4001}
    )
    assert result["errors"] == {CONF_HOST: "invalid_host"}

    # Connection error handled
    mock_client_io["test_connection"].side_effect = MercuryConnectionError("refused")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "::1", CONF_PORT: 4001}
    )
    assert result["errors"] == {"base": "cannot_connect"}

    # Valid IPv6 host advances to model selection step
    mock_client_io["test_connection"].side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "::1", CONF_PORT: 4001}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "meter_model"

    # Choose Mercury 236 (v2)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MODEL: MeterModel.MERCURY_236.value}
    )
    assert result["step_id"] == "meter"

    # Blank name rejected
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "  ", CONF_ADDRESS: 0, CONF_TARIFFS: 2, CONF_PASSWORD: "111111"},
    )
    assert result["errors"] == {CONF_NAME: "invalid_name"}

    # Invalid password format rejected
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Main", CONF_ADDRESS: 0, CONF_TARIFFS: 2, CONF_PASSWORD: "abc"},
    )
    assert result["errors"] == {CONF_PASSWORD: "invalid_password"}

    # Auth error handled (auto-detect tries hex then ascii; both fail here)
    mock_client_io["read_device_info"].side_effect = MercuryAuthError("denied")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Main", CONF_ADDRESS: 0, CONF_TARIFFS: 2, CONF_PASSWORD: "222222"},
    )
    assert result["errors"] == {"base": "invalid_auth"}

    # Auto-detect fallback: first attempt (hex) raises AuthError, retry (ascii) succeeds
    mock_client_io["read_device_info"].side_effect = [
        MercuryAuthError("hex denied"),
        DeviceInfoData(
            network_address=7, serial_number="23601234", firmware_version="9.2.1"
        ),
    ]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "  Main Meter  ",
            CONF_ADDRESS: 0,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Mercury (::1:4001)"
    entry = result["result"]
    assert entry is not None
    subentry = next(iter(entry.subentries.values()))
    assert subentry.title == "Main Meter"
    assert subentry.data[CONF_MODEL] == MeterModel.MERCURY_236.value
    assert subentry.data[CONF_PASSWORD_ENCODING] == PASSWORD_ENCODING_ASCII
    assert subentry.data[CONF_SERIAL_NUMBER] == "23601234"


async def test_user_tcp_flow_v1_mercury_206_no_password(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_TCP}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.5", CONF_PORT: 4001}
    )
    assert result["step_id"] == "meter_model"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MODEL: MeterModel.MERCURY_206.value}
    )
    assert result["step_id"] == "meter"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Flat 1P", CONF_ADDRESS: 12345678, CONF_TARIFFS: 2},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry is not None
    subentry = next(iter(entry.subentries.values()))
    assert subentry.data[CONF_MODEL] == MeterModel.MERCURY_206.value
    assert subentry.data[CONF_ADDRESS] == 12345678
    assert CONF_PASSWORD not in subentry.data
    assert CONF_PASSWORD_ENCODING not in subentry.data


async def test_user_serial_flow_and_duplicate_abort(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    assert result["step_id"] == CONNECTION_TYPE_SERIAL

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SERIAL_PORT: "   ", CONF_BAUDRATE: "9600"},
    )
    assert result["errors"] == {CONF_SERIAL_PORT: "invalid_serial_port"}

    # Offline ESPHome proxy stub surfaces as cannot_connect
    mock_client_io["test_connection"].side_effect = ConfigEntryNotReady("not loaded")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SERIAL_PORT: "/dev/ttyUSB0", CONF_BAUDRATE: "57600"},
    )
    assert result["errors"] == {"base": "cannot_connect"}

    # Unexpected transport exception surfaces as unknown
    mock_client_io["test_connection"].side_effect = RuntimeError("boom")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SERIAL_PORT: "/dev/ttyUSB0", CONF_BAUDRATE: "57600"},
    )
    assert result["errors"] == {"base": "unknown"}

    mock_client_io["test_connection"].side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SERIAL_PORT: "/dev/ttyUSB0", CONF_BAUDRATE: "57600"},
    )
    assert result["step_id"] == "meter_model"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MODEL: MeterModel.MERCURY_234.value}
    )

    # Unexpected error during meter probe surfaces as unknown
    mock_client_io["read_device_info"].side_effect = RuntimeError("unexpected")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Garage",
            CONF_ADDRESS: 1,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["errors"] == {"base": "unknown"}

    mock_client_io["read_device_info"].side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Garage",
            CONF_ADDRESS: 1,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
        CONF_SERIAL_PORT: "/dev/ttyUSB0",
        CONF_BAUDRATE: 57600,
    }

    dup = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    dup = await hass.config_entries.flow.async_configure(
        dup["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    dup = await hass.config_entries.flow.async_configure(
        dup["flow_id"],
        {CONF_SERIAL_PORT: "/dev/ttyUSB0", CONF_BAUDRATE: "9600"},
    )
    assert dup["type"] is FlowResultType.ABORT
    assert dup["reason"] == "already_configured"


async def test_user_esphome_serial_proxy_title(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    proxy_url = "esphome-hass://esphome/01JENTRYID?port_name=RS485+Cabinet"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SERIAL_PORT: proxy_url, CONF_BAUDRATE: "9600"},
    )
    assert result["step_id"] == "meter_model"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MODEL: MeterModel.MERCURY_236.value}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Cabinet",
            CONF_ADDRESS: 0,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Mercury (ESPHome: RS485 Cabinet)"


async def test_reconfigure_bus_flow(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry(host="192.168.1.50", port=4001)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    other_entry = make_tcp_entry(host="10.0.0.9", port=5000, subentries=[])
    other_entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_TCP}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "10.0.0.9", CONF_PORT: 5000}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_TCP}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.99", CONF_PORT: 4002}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == "tcp:192.168.1.99:4002"
    assert mock_client_io["close"].await_count >= 1


async def test_subentry_add_mixed_protocols_and_reconfigure(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_236,
                title="Meter 1",
                address=1,
                serial_number="11111111",
            )
        ]
    )
    entry.add_to_hass(hass)

    # Attempting to add subentry while parent is not loaded aborts
    aborted = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_USER},
    )
    assert aborted["type"] is FlowResultType.ABORT
    assert aborted["reason"] == "entry_not_loaded"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Add a second v2 meter: select model first
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_USER},
    )
    assert result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_MODEL: MeterModel.MERCURY_203_2TD.value}
    )
    assert result["step_id"] == "meter"

    # Duplicate v2 address rejected
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Meter 2",
            CONF_ADDRESS: 1,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["errors"] == {CONF_ADDRESS: "address_already_configured"}

    # Broadcast address 0 rejected when another v2 meter exists
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Meter 2",
            CONF_ADDRESS: 0,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["errors"] == {CONF_ADDRESS: "broadcast_multiple_meters"}

    # Duplicate name rejected
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Meter 1",
            CONF_ADDRESS: 2,
            CONF_TARIFFS: 2,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["errors"] == {CONF_NAME: "name_already_exists"}

    # Unique v2 1-phase meter added
    mock_client_io["read_device_info"].return_value = DeviceInfoData(
        network_address=2, serial_number="22222222", firmware_version="9.2.1"
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Meter 2",
            CONF_ADDRESS: 2,
            CONF_TARIFFS: 3,
            CONF_PASSWORD: "111111",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.subentries) == 2

    # Also add a v1 Mercury 206 meter on the same bus!
    v1_flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_USER},
    )
    v1_flow = await hass.config_entries.subentries.async_configure(
        v1_flow["flow_id"], {CONF_MODEL: MeterModel.MERCURY_206.value}
    )
    assert v1_flow["step_id"] == "meter"
    v1_flow = await hass.config_entries.subentries.async_configure(
        v1_flow["flow_id"],
        {CONF_NAME: "Garage 206", CONF_ADDRESS: 12345678, CONF_TARIFFS: 2},
    )
    assert v1_flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.subentries) == 3

    # Reconfigure v1 meter (no password field)
    v1_id = next(
        sid for sid, sub in entry.subentries.items() if sub.title == "Garage 206"
    )
    reconf_v1 = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": v1_id},
    )
    assert reconf_v1["step_id"] == "reconfigure"
    reconf_v1 = await hass.config_entries.subentries.async_configure(
        reconf_v1["flow_id"],
        {CONF_NAME: "Workshop 206", CONF_ADDRESS: 12345678, CONF_TARIFFS: 3},
    )
    assert reconf_v1["type"] is FlowResultType.ABORT
    assert reconf_v1["reason"] == "reconfigure_successful"
    assert entry.subentries[v1_id].title == "Workshop 206"
    assert entry.subentries[v1_id].data[CONF_TARIFFS] == 3

    # Reconfigure v2 meter keeping password blank
    m2_id = next(sid for sid, sub in entry.subentries.items() if sub.title == "Meter 2")
    reconf_v2 = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": m2_id},
    )
    assert reconf_v2["step_id"] == "reconfigure"
    reconf_v2 = await hass.config_entries.subentries.async_configure(
        reconf_v2["flow_id"],
        {CONF_NAME: "Studio 203", CONF_ADDRESS: 2, CONF_TARIFFS: 4},
    )
    assert reconf_v2["type"] is FlowResultType.ABORT
    assert reconf_v2["reason"] == "reconfigure_successful"
    assert entry.subentries[m2_id].data[CONF_PASSWORD] == "111111"


async def test_reauth_skips_v1_meters_and_updates_v2(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_206,
                title="Unauth 206",
                address=12345678,
                serial_number="12345678",
            ),
            make_meter_subentry(
                model=MeterModel.MERCURY_236,
                title="Meter A",
                address=1,
                serial_number="11111111",
            ),
            make_meter_subentry(
                model=MeterModel.MERCURY_234,
                title="Meter B",
                address=2,
                serial_number="22222222",
            ),
        ]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    meter_b_id = next(
        sid for sid, sub in entry.subentries.items() if sub.title == "Meter B"
    )
    entry.runtime_data.coordinators[meter_b_id].auth_failed = True

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {SELECTED_SUBENTRY: meter_b_id, CONF_PASSWORD: "bad"},
    )
    assert result["errors"] == {CONF_PASSWORD: "invalid_password"}

    mock_client_io["read_device_info"].side_effect = MercuryAuthError("denied")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {SELECTED_SUBENTRY: meter_b_id, CONF_PASSWORD: "999999"},
    )
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client_io["read_device_info"].side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {SELECTED_SUBENTRY: meter_b_id, CONF_PASSWORD: "654321"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.subentries[meter_b_id].data[CONF_PASSWORD] == "654321"
    assert (
        entry.subentries[meter_b_id].data[CONF_PASSWORD_ENCODING]
        == PASSWORD_ENCODING_HEX
    )
