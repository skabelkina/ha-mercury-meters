"""Async transport and v1/v2 client tests against Mercury emulators."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import ConfigEntryNotReady
import pytest
from serialx import Parity, SerialException, StopBits

from custom_components.mercury_meters.client import (
    MercuryV1Client,
    MercuryV2Client,
    create_meter_client,
)
from custom_components.mercury_meters.const import (
    CONF_MODEL,
    CONF_TARIFFS,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    PASSWORD_ENCODING_ASCII,
    PASSWORD_ENCODING_HEX,
)
from custom_components.mercury_meters.device_specs import MeterModel, get_meter_spec
from custom_components.mercury_meters.exceptions import (
    MercuryAuthError,
    MercuryConnectionError,
    MercuryProtocolError,
)
from custom_components.mercury_meters.protocol_v2 import (
    CommandCode,
    InstantBWRI,
    ParamId,
    StatusCode,
    build_frame,
)
from custom_components.mercury_meters.transport import MercuryTransport
from emulators.base_emulator import BaseTcpEmulator
from emulators.mercury_v1_emulator import MercuryV1Emulator, MercuryV1MeterState
from emulators.mercury_v2_emulator import MercuryV2Emulator, MercuryV2MeterState


class _InMemoryBusTransport(MercuryTransport):
    """Async in-memory RS-485 bus bridged to one or more emulators."""

    def __init__(self, *emulators: BaseTcpEmulator) -> None:
        super().__init__(
            connection_type=CONNECTION_TYPE_TCP,
            host="127.0.0.1",
            port=9701,
            inter_command_delay=0.0,
        )
        self._emulators = list(emulators)

    async def async_send(self, frame: bytes, response_size: int) -> bytes:
        del response_size
        for emulator in self._emulators:
            response = emulator.process_frame(frame)
            if response is not None:
                return response
        return b""


@asynccontextmanager
async def _async_emulator_server(
    emulator: BaseTcpEmulator,
) -> AsyncIterator[tuple[str, int]]:
    """Run an asyncio TCP server backed by an emulator's framing."""

    async def _handle_client(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        buf = bytearray()
        try:
            while True:
                chunk = await reader.read(256)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    expected_len = emulator.expected_request_len(bytes(buf))
                    if expected_len is None or len(buf) < expected_len:
                        break
                    frame = bytes(buf[:expected_len])
                    del buf[:expected_len]
                    response = emulator.process_frame(frame)
                    if response is not None:
                        writer.write(response)
                        await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(_handle_client, "127.0.0.1", 0)
    sock = server.sockets[0]
    host, port = sock.getsockname()[:2]
    try:
        yield host, int(port)
    finally:
        server.close()
        await server.wait_closed()


async def test_v2_three_phase_roundtrip_with_smart_sensors() -> None:
    state = MercuryV2MeterState(
        model_label="Mercury 234",
        phases=3,
        address=7,
        password="111111",
        password_encoding="hex",
        active_power=(-1250.5, -500.0, -350.5, -400.0),
        reactive_power=(-220.4, -70.0, -80.4, -70.0),
    )
    emulator = MercuryV2Emulator(state=state)
    client = MercuryV2Client(
        transport=_InMemoryBusTransport(emulator),
        spec=get_meter_spec(MeterModel.MERCURY_234),
        address=7,
        password="111111",
        tariffs=2,
    )

    info = await client.async_read_device_info()
    assert info.network_address == 7
    assert info.serial_number == "23601234"
    assert info.manufacture_date == "2023-06-15"
    assert info.firmware_version == "9.2.1"
    assert info.variant_flags is not None
    assert info.variant_flags["phases"] == 3

    data = await client.async_poll()
    assert data["voltage_l1"] == 230.15
    assert data["line_voltage_l1_l2"] == 398.5
    assert data["current_l3"] == 4.12
    assert data["active_power_total"] == -1250.5
    assert data["reactive_power_total"] == -220.4
    assert data["apparent_power_total"] == 2118.4
    assert data["power_factor_total"] == 0.95
    assert data["frequency"] == 50.01
    assert data["phase_angle_l1_l2"] == 120.0
    assert data["voltage_thd_l2"] == 2.01
    assert data["energy_total"] == 1245.678
    assert data["energy_total_reverse"] is None
    assert data["energy_l1"] == 410.12
    assert data["energy_tariff_1"] == 845.12
    assert data["energy_tariff_2"] == 400.558
    assert "energy_tariff_3" not in data
    assert data["energy_today"] == 12.345
    assert data["energy_yesterday"] == 18.92
    assert data["internal_temperature"] == 26
    assert data["active_tariff"] == 1


async def test_v2_single_phase_and_ascii_password_autodetect() -> None:
    state = MercuryV2MeterState(
        model_label="Mercury 208",
        phases=1,
        address=20,
        password="111111",
        password_encoding="ascii",
        serial_number=(20, 80, 11, 22),
        voltage=(232.10, 0.0, 0.0),
        current=(5.500, 0.0, 0.0),
        current_neutral=0.045,
        active_power=(1250.0, 0.0, 0.0, 0.0),
        reactive_power=(120.0, 0.0, 0.0, 0.0),
        apparent_power=(1255.7, 0.0, 0.0, 0.0),
        power_factor=(0.995, 0.0, 0.0, 0.0),
        internal_temperature=31,
    )
    emulator = MercuryV2Emulator(state=state)
    # Start with wrong encoding (hex) and verify auto-detection flips to ascii
    client = MercuryV2Client(
        transport=_InMemoryBusTransport(emulator),
        spec=get_meter_spec(MeterModel.MERCURY_208),
        address=20,
        password="111111",
        password_encoding=PASSWORD_ENCODING_HEX,
        tariffs=2,
    )
    info, detected = await client.async_detect_and_read_device_info()
    assert detected == PASSWORD_ENCODING_ASCII
    assert info.serial_number == "20801122"

    data = await client.async_poll()
    assert data["voltage"] == 232.1
    assert data["current"] == 5.5
    assert data["current_neutral"] == 0.045
    assert data["active_power"] == 1250.0
    assert data["reactive_power"] == 120.0
    assert data["apparent_power"] == 1255.7
    assert data["power_factor"] == 0.995
    assert data["internal_temperature"] == 31
    assert "voltage_l1" not in data


async def test_v1_mercury_206_and_200_silent_drop_caching() -> None:
    # 1) Full Mercury 206
    m206 = MercuryV1Emulator(
        state=MercuryV1MeterState(address=12345678, extended_m206=True)
    )
    client_206 = MercuryV1Client(
        transport=_InMemoryBusTransport(m206),
        spec=get_meter_spec(MeterModel.MERCURY_206),
        address=12345678,
        tariffs=2,
    )
    info = await client_206.async_read_device_info()
    assert info.serial_number == "12345678"
    assert info.firmware_version == "4.12"
    assert info.manufacture_date == "2023-06-15"

    data = await client_206.async_poll()
    assert data["voltage"] == 231.4
    assert data["current"] == 4.25
    assert data["active_power"] == 950.0
    assert data["reactive_power"] == 210.0
    assert data["apparent_power"] == 973.0
    assert data["power_factor"] == 0.976
    assert data["frequency"] == 50.02
    assert data["battery_voltage"] == 3.65
    assert data["active_tariff"] == 1
    assert data["energy_tariff_1"] == 845.12
    assert data["energy_tariff_2"] == 400.56
    assert data["energy_total"] == 1245.68
    assert data["reactive_energy_total"] == 312.45
    assert data["operating_time"] == 12345
    assert data["battery_operating_time"] == 120

    # 2) Mercury 200 emulator queried as Mercury 206 silently drops extended cmds
    m200 = MercuryV1Emulator(
        state=MercuryV1MeterState(address=87654321, extended_m206=False)
    )
    transport = _InMemoryBusTransport(m200)
    client_fallback = MercuryV1Client(
        transport=transport,
        spec=get_meter_spec(MeterModel.MERCURY_206),
        address=87654321,
        tariffs=2,
    )
    data2 = await client_fallback.async_poll()
    assert data2["voltage"] == 231.4
    assert data2["energy_total"] == 1245.68
    assert "reactive_power" not in data2
    assert "reactive_power" in client_fallback._unsupported
    assert "grid_extra" in client_fallback._unsupported


async def test_mixed_v1_and_v2_meters_sharing_single_bus() -> None:
    emu_v2 = MercuryV2Emulator(state=MercuryV2MeterState(address=1))
    emu_v1 = MercuryV1Emulator(state=MercuryV1MeterState(address=12345678))
    shared_bus = _InMemoryBusTransport(emu_v2, emu_v1)

    c_v2 = create_meter_client(
        shared_bus,
        {
            CONF_MODEL: MeterModel.MERCURY_236.value,
            "address": 1,
            "password": "111111",
            CONF_TARIFFS: 2,
        },
    )
    c_v1 = create_meter_client(
        shared_bus,
        {
            CONF_MODEL: MeterModel.MERCURY_206.value,
            "address": 12345678,
            CONF_TARIFFS: 2,
        },
    )

    d_v2 = await c_v2.async_poll()
    d_v1 = await c_v1.async_poll()
    assert d_v2["voltage_l1"] == 230.15
    assert d_v1["voltage"] == 231.4


async def test_v2_broadcast_wrong_password_and_illegal_cmd_caching() -> None:
    emulator = MercuryV2Emulator(state=MercuryV2MeterState(address=7))
    transport = _InMemoryBusTransport(emulator)
    spec = get_meter_spec(MeterModel.MERCURY_236)

    broadcast = MercuryV2Client(
        transport=transport, spec=spec, address=0, password="111111"
    )
    info = await broadcast.async_read_device_info()
    assert info.network_address == 7

    bad = MercuryV2Client(transport=transport, spec=spec, address=7, password="222222")
    with pytest.raises(MercuryAuthError):
        await bad.async_read_device_info()

    # ILLEGAL_CMD cached on optional reactive power, whereas bad CRC raises
    orig_process = emulator.process_frame
    calls = 0

    def _no_reactive(frame: bytes) -> bytes | None:
        nonlocal calls
        if (
            len(frame) == 6
            and frame[1] == CommandCode.READ_PARAM
            and frame[2] == ParamId.INSTANT_VALUE
            and frame[3] == InstantBWRI.REACTIVE_POWER
        ):
            calls += 1
            return build_frame(7, bytes([StatusCode.ILLEGAL_CMD]))
        return orig_process(frame)

    emulator.process_frame = _no_reactive  # type: ignore[method-assign]
    c = MercuryV2Client(transport=transport, spec=spec, address=7, password="111111")
    d1 = await c.async_poll()
    assert "reactive_power_total" not in d1
    assert calls == 1
    # Second poll skips cached unsupported command
    await c.async_poll()
    assert calls == 1

    # Corrupt CRC on another register raises MercuryProtocolError
    def _corrupt_voltage(frame: bytes) -> bytes | None:
        if (
            len(frame) == 6
            and frame[1] == CommandCode.READ_PARAM
            and frame[2] == ParamId.INSTANT_VALUE
            and frame[3] == InstantBWRI.VOLTAGE
        ):
            return b"\x07\x01\x02\x03\x04\x05\x06\x07\x08\x09\xde\xad"
        return orig_process(frame)

    emulator.process_frame = _corrupt_voltage  # type: ignore[method-assign]
    with pytest.raises(MercuryProtocolError, match="CRC mismatch"):
        await c.async_poll()


async def test_real_tcp_transport_and_reconnect_after_eof(socket_enabled: None) -> None:
    del socket_enabled
    emulator = MercuryV2Emulator(state=MercuryV2MeterState(address=7))
    async with _async_emulator_server(emulator) as (host, port):
        transport = MercuryTransport(
            connection_type=CONNECTION_TYPE_TCP,
            host=host,
            port=port,
            timeout=1.5,
            inter_command_delay=0.0,
        )
        client = MercuryV2Client(
            transport=transport,
            spec=get_meter_spec(MeterModel.MERCURY_236),
            address=7,
            password="111111",
        )
        try:
            await transport.async_test_connection()
            data = await client.async_poll()
            assert data["voltage_l1"] == 230.15

            assert transport._reader is not None
            transport._reader.feed_eof()
            data2 = await client.async_poll()
            assert data2["energy_total"] == 1245.678
        finally:
            await transport.async_close()


async def test_serial_transport_open_and_error() -> None:
    mock_reader = MagicMock(spec=asyncio.StreamReader)
    mock_reader.at_eof.return_value = False
    mock_writer = MagicMock(spec=asyncio.StreamWriter)
    mock_writer.is_closing.return_value = False
    mock_writer.wait_closed = AsyncMock()
    mock_writer.transport = MagicMock()

    with patch(
        "custom_components.mercury_meters.transport.open_serial_connection",
        new_callable=AsyncMock,
        return_value=(mock_reader, mock_writer),
    ) as mock_open:
        transport = MercuryTransport(
            connection_type=CONNECTION_TYPE_SERIAL,
            serial_port="/dev/ttyUSB0",
            baudrate=57600,
        )
        await transport.async_test_connection()
        mock_open.assert_awaited_once_with(
            url="/dev/ttyUSB0",
            baudrate=57600,
            bytesize=8,
            parity=Parity.NONE,
            stopbits=StopBits.ONE,
        )
        assert transport.endpoint == "/dev/ttyUSB0"
        await transport.async_close()
        mock_writer.close.assert_called_once()

    with patch(
        "custom_components.mercury_meters.transport.open_serial_connection",
        new_callable=AsyncMock,
        side_effect=SerialException("Permission denied"),
    ):
        bad_transport = MercuryTransport(
            connection_type=CONNECTION_TYPE_SERIAL,
            serial_port="/dev/ttyUSB0",
        )
        with pytest.raises(MercuryConnectionError):
            await bad_transport.async_test_connection()

    # ESPHome serial proxy stub raises ConfigEntryNotReady and must propagate
    with patch(
        "custom_components.mercury_meters.transport.open_serial_connection",
        new_callable=AsyncMock,
        side_effect=ConfigEntryNotReady("ESPHome has not loaded yet"),
    ):
        proxy_transport = MercuryTransport(
            connection_type=CONNECTION_TYPE_SERIAL,
            serial_port="esphome-hass://esphome/entry1?port_name=RS485",
        )
        with pytest.raises(ConfigEntryNotReady):
            await proxy_transport.async_test_connection()
