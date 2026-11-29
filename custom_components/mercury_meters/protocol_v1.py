"""Mercury 200 / 206 (Protocol v1) framing, validation, and BCD decoders.

Implements the stateless 4-byte address RS-485 binary protocol documented in
``docs/mercury-protocol-obmena-1.pdf`` for single-phase Mercury 200 and 206
electricity meters.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import struct

from .const import V1_MAX_ADDRESS, V1_MIN_ADDRESS
from .exceptions import MercuryProtocolError
from .protocol_common import CRC_SIZE, append_crc16, decode_bcd, verify_crc16

V1_ADDR_SIZE = 4
V1_CMD_SIZE = 1
V1_HEADER_SIZE = V1_ADDR_SIZE + V1_CMD_SIZE
V1_OVERHEAD = V1_HEADER_SIZE + CRC_SIZE  # 7 bytes


class V1Command(IntEnum):
    """Mercury 200 / 206 read command codes."""

    READ_CURRENT_POWER = 0x26
    READ_ACTIVE_ENERGY = 0x27
    READ_VERSION = 0x28
    READ_BATTERY_VOLTAGE = 0x29
    READ_TARIFF_COUNT = 0x2E
    READ_SERIAL = 0x2F
    READ_ACTIVE_TARIFF = 0x60
    READ_UIP = 0x63
    READ_VARIANT = 0x65
    READ_MANUFACTURE_DATE = 0x66
    READ_OPERATING_TIME = 0x69
    READ_GRID_EXTRA = 0x81
    READ_REACTIVE_ENERGY = 0x85
    READ_PARAM = 0x86


class V1ParamId(IntEnum):
    """Parameter selectors (i6) for command 0x86."""

    REACTIVE_POWER = 0x00
    RELAY_STATE = 0x01
    COS_AND_APPARENT_POWER = 0x02


@dataclass(frozen=True)
class V1UIPValues:
    """Instantaneous voltage (V), current (A), and active power (W)."""

    voltage: float
    current: float
    active_power: float


@dataclass(frozen=True)
class V1GridExtraValues:
    """Network frequency (Hz) and active tariff (1..4) from command 0x81."""

    frequency: float
    active_tariff: int
    flags: int


@dataclass(frozen=True)
class V1OperatingTimeValues:
    """Powered and battery operating times (hours) from command 0x69."""

    powered_hours: int
    battery_hours: int


def validate_v1_address(address: int) -> None:
    """Validate 4-byte Mercury 200/206 RS-485 address (serial number)."""
    if not V1_MIN_ADDRESS <= address <= V1_MAX_ADDRESS:
        raise MercuryProtocolError(
            f"Mercury 200/206 address must be between {V1_MIN_ADDRESS} "
            f"and {V1_MAX_ADDRESS}, got {address}"
        )


def build_v1_frame(address: int, cmd: int, params: bytes = b"") -> bytes:
    """Construct a complete Mercury 200/206 request frame with LE CRC-16."""
    validate_v1_address(address)
    return append_crc16(struct.pack(">IB", address, cmd) + params)


def validate_v1_response(
    response: bytes,
    expected_address: int,
    expected_cmd: int,
    expected_payload_len: int,
) -> bytes:
    """Validate a Mercury 200/206 response frame and return its data payload."""
    expected_frame_len = V1_OVERHEAD + expected_payload_len
    if len(response) != expected_frame_len:
        raise MercuryProtocolError(
            f"Unexpected v1 response size for cmd 0x{expected_cmd:02X}: "
            f"got {len(response)} bytes, expected {expected_frame_len}"
        )

    verify_crc16(response)

    responder_address, cmd = struct.unpack(">IB", response[:V1_HEADER_SIZE])
    if responder_address != expected_address:
        raise MercuryProtocolError(
            f"Address mismatch: received {responder_address}, expected {expected_address}"
        )
    if cmd != expected_cmd:
        raise MercuryProtocolError(
            f"Command mismatch: received 0x{cmd:02X}, expected 0x{expected_cmd:02X}"
        )

    return response[V1_HEADER_SIZE:-CRC_SIZE]


def decode_v1_uip(payload: bytes) -> V1UIPValues:
    """Decode 7-byte U/I/P payload (command 0x63)."""
    if len(payload) != 7:
        raise MercuryProtocolError(f"Expected 7-byte UIP payload, got {len(payload)}")
    voltage = round(decode_bcd(payload[0:2]) / 10.0, 2)
    current = round(decode_bcd(payload[2:4]) / 100.0, 3)
    active_power = float(decode_bcd(payload[4:7]))
    return V1UIPValues(voltage=voltage, current=current, active_power=active_power)


def decode_v1_energy_4t(payload: bytes) -> tuple[float, float, float, float]:
    """Decode 16-byte 4-tariff energy payload (commands 0x27 / 0x85) in kWh/kvarh."""
    if len(payload) != 16:
        raise MercuryProtocolError(
            f"Expected 16-byte energy payload, got {len(payload)}"
        )
    t1 = round(decode_bcd(payload[0:4]) / 100.0, 4)
    t2 = round(decode_bcd(payload[4:8]) / 100.0, 4)
    t3 = round(decode_bcd(payload[8:12]) / 100.0, 4)
    t4 = round(decode_bcd(payload[12:16]) / 100.0, 4)
    return (t1, t2, t3, t4)


def decode_v1_battery_voltage(payload: bytes) -> float:
    """Decode 2-byte lithium battery voltage payload (command 0x29) in V."""
    if len(payload) != 2:
        raise MercuryProtocolError(
            f"Expected 2-byte battery voltage payload, got {len(payload)}"
        )
    return round(decode_bcd(payload) / 100.0, 2)


def decode_v1_active_tariff(payload: bytes) -> int:
    """Decode 1-byte active tariff payload (command 0x60), returning 1..4."""
    if len(payload) != 1:
        raise MercuryProtocolError(
            f"Expected 1-byte active tariff payload, got {len(payload)}"
        )
    tariff = payload[0]
    if not 1 <= tariff <= 4:
        raise MercuryProtocolError(f"Invalid active tariff value: {tariff}")
    return tariff


def decode_v1_grid_extra(payload: bytes) -> V1GridExtraValues:
    """Decode 10-byte grid frequency & tariff payload (command 0x81)."""
    if len(payload) != 10:
        raise MercuryProtocolError(
            f"Expected 10-byte grid extra payload, got {len(payload)}"
        )
    frequency = round(decode_bcd(payload[0:2]) / 100.0, 2)
    tariff = payload[2] + 1
    flags = payload[3]
    return V1GridExtraValues(frequency=frequency, active_tariff=tariff, flags=flags)


def decode_v1_reactive_power(payload: bytes) -> float:
    """Decode 3-byte reactive power payload (command 0x86 0x00) in var."""
    if len(payload) != 3:
        raise MercuryProtocolError(
            f"Expected 3-byte reactive power payload, got {len(payload)}"
        )
    return float(decode_bcd(payload))


def decode_v1_cos_and_apparent(payload: bytes) -> tuple[float, float]:
    """Decode 5-byte cos(phi) + apparent power payload (command 0x86 0x02)."""
    if len(payload) != 5:
        raise MercuryProtocolError(
            f"Expected 5-byte cos/apparent payload, got {len(payload)}"
        )
    is_negative = bool(payload[0] & 0x80)
    cos_bytes = bytes([payload[0] & 0x7F, payload[1]])
    cos_phi = round(decode_bcd(cos_bytes) / 1000.0, 3)
    if is_negative:
        cos_phi = -cos_phi
    apparent_power = float(decode_bcd(payload[2:5]))
    return cos_phi, apparent_power


def decode_v1_operating_time(payload: bytes) -> V1OperatingTimeValues:
    """Decode 6-byte operating time payload (command 0x69) in hours."""
    if len(payload) != 6:
        raise MercuryProtocolError(
            f"Expected 6-byte operating time payload, got {len(payload)}"
        )
    return V1OperatingTimeValues(
        powered_hours=decode_bcd(payload[0:3]),
        battery_hours=decode_bcd(payload[3:6]),
    )


def decode_v1_version(payload: bytes) -> str:
    """Decode 6-byte firmware version payload (command 0x28)."""
    if len(payload) != 6:
        raise MercuryProtocolError(
            f"Expected 6-byte version payload, got {len(payload)}"
        )
    return f"{payload[0]}.{payload[1]}"


def decode_v1_serial(payload: bytes) -> str:
    """Decode 4-byte binary serial number payload (command 0x2F)."""
    if len(payload) != 4:
        raise MercuryProtocolError(
            f"Expected 4-byte serial payload, got {len(payload)}"
        )
    return str(struct.unpack(">I", payload)[0])


def decode_v1_manufacture_date(payload: bytes) -> str:
    """Decode 3-byte BCD manufacture date payload (command 0x66)."""
    if len(payload) != 3:
        raise MercuryProtocolError(
            f"Expected 3-byte manufacture date payload, got {len(payload)}"
        )
    day = decode_bcd(payload[0:1])
    month = decode_bcd(payload[1:2])
    year = decode_bcd(payload[2:3])
    return f"{2000 + year:04d}-{month:02d}-{day:02d}"


def decode_v1_variant(payload: bytes) -> dict[str, bool]:
    """Decode 2-byte execution variant word (command 0x65)."""
    if len(payload) != 2:
        raise MercuryProtocolError(
            f"Expected 2-byte variant payload, got {len(payload)}"
        )
    return {
        "dual_current_sensor": payload[0] == 0x55,
        "built_in_relay": payload[1] == 0x55,
    }
