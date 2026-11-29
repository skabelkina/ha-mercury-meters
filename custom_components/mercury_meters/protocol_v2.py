"""Unified Mercury (Protocol v2) framing, validation, and binary decoders.

Implements the Incotex binary RS-485 protocol documented in
``docs/merkuriy-sistema-komand-ver-1-ot-2024-08-30.pdf`` for single-phase
(150, 203.2TD, 204, 208) and three-phase (230, 231, 234, 236, 238, 350) meters.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import struct
from typing import Any

from .const import (
    ACCESS_LEVEL_USER,
    PASSWORD_ENCODING_ASCII,
    PASSWORD_ENCODING_HEX,
    PASSWORD_LENGTH,
    V2_MAX_ADDRESS,
    V2_MIN_ADDRESS,
)
from .exceptions import MercuryAuthError, MercuryProtocolError
from .protocol_common import CRC_SIZE, PasswordEncoding, append_crc16, verify_crc16

V2_ADDR_SIZE = 1
V2_MIN_FRAME_SIZE = V2_ADDR_SIZE + 1 + CRC_SIZE  # 4 bytes (1-byte status frame)

UNAVAILABLE_2B = b"\xff\xff"
UNAVAILABLE_3B = b"\xff\xff\xff"
UNAVAILABLE_4B = b"\xff\xff\xff\xff"

SIGN_BIT_ACTIVE_POWER = 0x80
SIGN_BIT_REACTIVE_POWER = 0x40


class CommandCode(IntEnum):
    """Unified Mercury protocol command codes."""

    TEST_CHANNEL = 0x00
    OPEN_CHANNEL = 0x01
    CLOSE_CHANNEL = 0x02
    READ_ENERGY = 0x05
    READ_PARAM = 0x08


class StatusCode(IntEnum):
    """Unified Mercury 1-byte response status codes (low nibble)."""

    OK = 0x00
    ILLEGAL_CMD = 0x01
    INTERNAL_COUNTER_ERR = 0x02
    PERMISSION_DENIED = 0x03
    CLOCK_ALREADY_CORRECTED = 0x04
    CHANNEL_ISNT_OPEN = 0x05


class PowerPeriod(IntEnum):
    """Energy accumulation periods for command 0x05."""

    RESET = 0
    TODAY = 4
    YESTERDAY = 5
    PER_PHASE = 6


class ParamId(IntEnum):
    """Parameter identifiers for command 0x08."""

    SERIAL_NUMBER = 0x00
    FIRMWARE_VERSION = 0x03
    INSTANT_SINGLE = 0x11
    VARIANT = 0x12
    INSTANT_VALUE = 0x16
    TARIFF_STATE = 0x17


class InstantBWRI(IntEnum):
    """BWRI selector bytes for instantaneous reads (0x08 0x11 / 0x08 0x16)."""

    ACTIVE_POWER = 0x00
    REACTIVE_POWER = 0x04
    APPARENT_POWER = 0x08
    VOLTAGE = 0x11
    CURRENT = 0x21
    CURRENT_NEUTRAL = 0x22
    POWER_FACTOR = 0x30
    FREQUENCY = 0x40
    PHASE_ANGLE = 0x51
    VOLTAGE_THD = 0x61
    TEMPERATURE = 0x70
    LINE_VOLTAGE = 0x81


@dataclass(frozen=True)
class Phase3Values:
    """Three-phase instantaneous measurement (L1, L2, L3)."""

    p1: float | None
    p2: float | None
    p3: float | None


@dataclass(frozen=True)
class Phase3WithSumValues:
    """Three-phase instantaneous measurement with phase sum."""

    total: float | None
    p1: float | None
    p2: float | None
    p3: float | None


@dataclass(frozen=True)
class EnergyVector:
    """Four-quadrant energy counter readings (kWh / kvarh)."""

    active_plus: float | None
    active_minus: float | None
    reactive_plus: float | None
    reactive_minus: float | None


_STATUS_MESSAGES: dict[int, str] = {
    StatusCode.ILLEGAL_CMD: "Illegal command or parameter",
    StatusCode.INTERNAL_COUNTER_ERR: "Internal meter error",
    StatusCode.PERMISSION_DENIED: "Permission denied (wrong password)",
    StatusCode.CLOCK_ALREADY_CORRECTED: "Clock already corrected today",
    StatusCode.CHANNEL_ISNT_OPEN: "Communication channel is not open",
}


def validate_v2_address(address: int) -> None:
    """Validate RS-485 network address (0=broadcast, 1..240=unicast)."""
    if not V2_MIN_ADDRESS <= address <= V2_MAX_ADDRESS:
        raise MercuryProtocolError(
            f"RS-485 address must be between {V2_MIN_ADDRESS} "
            f"and {V2_MAX_ADDRESS}, got {address}"
        )


def encode_password(
    password: str | bytes,
    encoding: PasswordEncoding = PASSWORD_ENCODING_HEX,
) -> bytes:
    r"""Encode a 6-byte Mercury v2 channel password.

    Supports:
    - Raw ``bytes`` of length 6.
    - Hex-prefixed string ``"0x..."`` containing 12 hex digits (6 raw bytes).
    - ``encoding="hex"`` (non-D models): 6 decimal digits mapped to ``0x00..0x09``
      (e.g. ``"111111"`` -> ``b"\x01\x01\x01\x01\x01\x01"``).
    - ``encoding="ascii"`` (D-series / SPODES models): 6 printable ASCII bytes
      (e.g. ``"111111"`` -> ``b"111111"`` = ``31 31 31 31 31 31``).
    """
    if isinstance(password, bytes):
        if len(password) != PASSWORD_LENGTH:
            raise MercuryProtocolError(
                f"Password must be {PASSWORD_LENGTH} bytes, got {len(password)}"
            )
        return password

    if password.lower().startswith("0x"):
        try:
            raw = bytes.fromhex(password[2:])
        except ValueError as err:
            raise MercuryProtocolError("Invalid hex password") from err
        if len(raw) != PASSWORD_LENGTH:
            raise MercuryProtocolError(
                f"Hex password must decode to {PASSWORD_LENGTH} bytes, got {len(raw)}"
            )
        return raw

    if encoding == PASSWORD_ENCODING_ASCII:
        if len(password) != PASSWORD_LENGTH or not all(
            0x20 <= ord(ch) <= 0x7E for ch in password
        ):
            raise MercuryProtocolError(
                f"ASCII password must be {PASSWORD_LENGTH} printable ASCII characters"
            )
        return password.encode("ascii")

    if encoding != PASSWORD_ENCODING_HEX:
        raise MercuryProtocolError(f"Unsupported password encoding: {encoding}")

    if len(password) != PASSWORD_LENGTH or not password.isdigit():
        raise MercuryProtocolError(
            f"Password must be {PASSWORD_LENGTH} digits, 6 ASCII characters, "
            "or 0x followed by 12 hex digits"
        )
    return bytes(int(ch) for ch in password)


def validate_password_format(password: str) -> None:
    """Validate that a user-supplied password can be encoded in HEX, ASCII, or 0x."""
    if password.lower().startswith("0x"):
        encode_password(password, PASSWORD_ENCODING_HEX)
        return
    encode_password(password, PASSWORD_ENCODING_ASCII)


def build_frame(address: int, body: bytes) -> bytes:
    """Construct a complete Mercury v2 request frame with little-endian CRC-16."""
    validate_v2_address(address)
    return append_crc16(bytes([address]) + body)


def build_check_channel(address: int) -> bytes:
    """Build test communication channel request (command 0x00)."""
    return build_frame(address, bytes([CommandCode.TEST_CHANNEL]))


def build_open_channel(address: int, password: bytes) -> bytes:
    """Build read-only (Level 1) open communication channel request (command 0x01)."""
    if len(password) != PASSWORD_LENGTH:
        raise MercuryProtocolError(
            f"Password must be {PASSWORD_LENGTH} bytes, got {len(password)}"
        )
    return build_frame(
        address, bytes([CommandCode.OPEN_CHANNEL, ACCESS_LEVEL_USER]) + password
    )


def build_close_channel(address: int) -> bytes:
    """Build close communication channel request (command 0x02)."""
    return build_frame(address, bytes([CommandCode.CLOSE_CHANNEL]))


def build_read_param(
    address: int,
    param_id: int,
    bwri: int | None = None,
) -> bytes:
    """Build parameter read request (command 0x08)."""
    body = (
        bytes([CommandCode.READ_PARAM, param_id])
        if bwri is None
        else bytes([CommandCode.READ_PARAM, param_id, bwri])
    )
    return build_frame(address, body)


def build_read_energy(
    address: int,
    period: PowerPeriod,
    tariff: int = 0,
) -> bytes:
    """Build energy counter read request (command 0x05)."""
    if not 0 <= tariff <= 4:
        raise MercuryProtocolError(f"Tariff must be 0..4, got {tariff}")
    array_byte = (int(period) & 0x0F) << 4
    return build_frame(address, bytes([CommandCode.READ_ENERGY, array_byte, tariff]))


def _raise_for_status(status_code: int) -> None:
    """Raise an appropriate exception for a non-zero Mercury v2 status code."""
    code = status_code & 0x0F
    if code == StatusCode.OK:
        return

    msg = _STATUS_MESSAGES.get(code, f"Unknown meter error code: 0x{code:02X}")
    if code == StatusCode.PERMISSION_DENIED:
        raise MercuryAuthError(msg, status_code=code)
    raise MercuryProtocolError(msg, status_code=code)


def _verify_crc_and_address(response: bytes, expected_address: int) -> int:
    """Verify CRC-16 and responder address, returning responder address."""
    verify_crc16(response)

    responder_address = response[0]
    if expected_address != 0 and responder_address != expected_address:
        raise MercuryProtocolError(
            f"Address mismatch: received {responder_address}, expected {expected_address}"
        )
    return responder_address


def validate_response(
    response: bytes,
    expected_payload_len: int,
    expected_address: int,
) -> tuple[int, bytes]:
    """Validate a Mercury v2 response frame and return ``(responder_addr, payload)``."""
    expected_frame_len = V2_ADDR_SIZE + expected_payload_len + CRC_SIZE

    if len(response) < V2_MIN_FRAME_SIZE:
        raise MercuryProtocolError(
            f"Response frame too short: got {len(response)} bytes, expected {expected_frame_len}"
        )

    if expected_payload_len != 1 and len(response) == V2_MIN_FRAME_SIZE:
        _verify_crc_and_address(response, expected_address)
        _raise_for_status(response[1])

    if len(response) != expected_frame_len:
        raise MercuryProtocolError(
            f"Unexpected response size: got {len(response)} bytes, expected {expected_frame_len}"
        )

    responder_address = _verify_crc_and_address(response, expected_address)
    return responder_address, response[V2_ADDR_SIZE:-CRC_SIZE]


def validate_status_response(response: bytes, expected_address: int) -> int:
    """Validate a 1-byte status response (test/open/close channel) and return address."""
    responder_address, payload = validate_response(response, 1, expected_address)
    _raise_for_status(payload[0])
    return responder_address


def decode_b3f(
    data: bytes,
    factor: float,
    *,
    sign_bit: int | None = None,
) -> float | None:
    """Decode a 3-byte Mercury v2 instantaneous value."""
    if len(data) != 3:
        raise MercuryProtocolError(f"Expected 3 bytes for B3F, got {len(data)}")
    if data == UNAVAILABLE_3B:
        return None
    raw = ((data[0] & 0x3F) << 16) | (data[2] << 8) | data[1]
    value = round(raw / factor, 4)
    if sign_bit is not None and (data[0] & sign_bit):
        value = -value
    return value


def decode_b4f(data: bytes, factor: float = 1000.0) -> float | None:
    """Decode a 4-byte Mercury v2 energy counter value (word-swapped LE)."""
    if len(data) != 4:
        raise MercuryProtocolError(f"Expected 4 bytes for B4F, got {len(data)}")
    if data == UNAVAILABLE_4B:
        return None
    raw = (data[1] << 24) | (data[0] << 16) | (data[3] << 8) | data[2]
    return round(raw / factor, 4)


def decode_3x3b(payload: bytes, factor: float) -> Phase3Values:
    """Decode 9-byte response (3 bytes per phase: L1, L2, L3)."""
    if len(payload) != 9:
        raise MercuryProtocolError(f"Expected 9-byte payload, got {len(payload)}")
    return Phase3Values(
        p1=decode_b3f(payload[0:3], factor),
        p2=decode_b3f(payload[3:6], factor),
        p3=decode_b3f(payload[6:9], factor),
    )


def decode_4x3b(
    payload: bytes,
    factor: float,
    *,
    sign_bit: int | None = None,
) -> Phase3WithSumValues:
    """Decode 12-byte response (3 bytes sum + 3 bytes per phase: L1, L2, L3)."""
    if len(payload) != 12:
        raise MercuryProtocolError(f"Expected 12-byte payload, got {len(payload)}")
    return Phase3WithSumValues(
        total=decode_b3f(payload[0:3], factor, sign_bit=sign_bit),
        p1=decode_b3f(payload[3:6], factor, sign_bit=sign_bit),
        p2=decode_b3f(payload[6:9], factor, sign_bit=sign_bit),
        p3=decode_b3f(payload[9:12], factor, sign_bit=sign_bit),
    )


def decode_4x4b(payload: bytes, factor: float = 1000.0) -> EnergyVector:
    """Decode 16-byte energy counter response (A+, A-, R+, R-)."""
    if len(payload) != 16:
        raise MercuryProtocolError(f"Expected 16-byte payload, got {len(payload)}")
    return EnergyVector(
        active_plus=decode_b4f(payload[0:4], factor),
        active_minus=decode_b4f(payload[4:8], factor),
        reactive_plus=decode_b4f(payload[8:12], factor),
        reactive_minus=decode_b4f(payload[12:16], factor),
    )


def decode_per_phase_energy(payload: bytes, factor: float = 1000.0) -> Phase3Values:
    """Decode 12-byte per-phase active energy A+ response (0x05 0x60 0x00)."""
    if len(payload) != 12:
        raise MercuryProtocolError(
            f"Expected 12-byte per-phase energy payload, got {len(payload)}"
        )
    return Phase3Values(
        p1=decode_b4f(payload[0:4], factor),
        p2=decode_b4f(payload[4:8], factor),
        p3=decode_b4f(payload[8:12], factor),
    )


def decode_thd_3x2b(payload: bytes) -> Phase3Values:
    """Decode 6-byte voltage harmonic distortion (THD) payload (0x08 0x16 0x61)."""
    if len(payload) != 6:
        raise MercuryProtocolError(f"Expected 6-byte THD payload, got {len(payload)}")
    values: list[float | None] = []
    for offset in (0, 2, 4):
        chunk = payload[offset : offset + 2]
        if chunk == UNAVAILABLE_2B:
            values.append(None)
        else:
            raw = struct.unpack("<H", chunk)[0]
            values.append(round(raw / 100.0, 2))
    return Phase3Values(p1=values[0], p2=values[1], p3=values[2])


def decode_temperature(payload: bytes) -> int | None:
    """Decode 2-byte signed internal meter temperature (0x08 0x11 0x70) in °C."""
    if len(payload) != 2:
        raise MercuryProtocolError(
            f"Expected 2-byte temperature payload, got {len(payload)}"
        )
    if payload == UNAVAILABLE_2B:
        return None
    return int(struct.unpack(">h", payload)[0])


def decode_active_tariff(payload: bytes) -> int:
    """Decode 2-byte tarifficator state payload (0x08 0x17), returning 1..4."""
    if len(payload) != 2:
        raise MercuryProtocolError(
            f"Expected 2-byte tariff state payload, got {len(payload)}"
        )
    return ((payload[1] >> 1) & 0x07) + 1


def decode_serial_and_date(payload: bytes) -> tuple[str, str]:
    """Decode 7-byte serial number and manufacture date (0x08 0x00)."""
    if len(payload) != 7:
        raise MercuryProtocolError(
            f"Expected 7-byte serial/date payload, got {len(payload)}"
        )
    serial_number = "".join(f"{byte:02d}" for byte in payload[0:4])
    day, month, year = payload[4], payload[5], payload[6]
    manufacture_date = f"{2000 + year:04d}-{month:02d}-{day:02d}"
    return serial_number, manufacture_date


def decode_firmware_version(payload: bytes) -> str:
    """Decode 3-byte firmware version (0x08 0x03)."""
    if len(payload) != 3:
        raise MercuryProtocolError(
            f"Expected 3-byte firmware payload, got {len(payload)}"
        )
    return f"{payload[0]}.{payload[1]}.{payload[2]}"


def decode_variant(payload: bytes) -> dict[str, Any]:
    """Decode 6-byte hardware variant flags (0x08 0x12)."""
    if len(payload) != 6:
        raise MercuryProtocolError(
            f"Expected 6-byte variant payload, got {len(payload)}"
        )
    return {
        "phases": 1 if (payload[1] & 0x10) else 3,
        "bidirectional": not bool(payload[1] & 0x80),
        "reactive_energy": not bool(payload[2] & 0x20),
        "built_in_relay": bool(payload[4] & 0x80),
        "per_phase_energy": bool(payload[4] & 0x01),
        "neutral_current": bool(payload[5] & 0x80),
        "extended_archives": bool(payload[5] & 0x40),
    }
