"""Shared binary protocol primitives and data types for Mercury meters."""

from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Any, Literal

from .exceptions import MercuryProtocolError

CRC_SIZE = 2

type MeterData = dict[str, float | int | None]
type PasswordEncoding = Literal["hex", "ascii"]


@dataclass(frozen=True)
class DeviceInfoData:
    """Static metadata read from a Mercury electricity meter."""

    network_address: int
    serial_number: str | None = None
    manufacture_date: str | None = None
    firmware_version: str | None = None
    variant_flags: dict[str, Any] | None = None


def calculate_crc16(data: bytes | bytearray) -> int:
    """Compute Modbus RTU CRC-16 checksum (poly 0xA001, init 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def append_crc16(payload: bytes) -> bytes:
    """Append a little-endian Modbus RTU CRC-16 checksum to ``payload``."""
    return payload + struct.pack("<H", calculate_crc16(payload))


def verify_crc16(frame: bytes) -> None:
    """Verify trailing little-endian Modbus RTU CRC-16 or raise MercuryProtocolError."""
    if len(frame) <= CRC_SIZE:
        raise MercuryProtocolError(f"Frame too short for CRC: {len(frame)} bytes")
    received_crc = struct.unpack("<H", frame[-CRC_SIZE:])[0]
    calculated_crc = calculate_crc16(frame[:-CRC_SIZE])
    if received_crc != calculated_crc:
        raise MercuryProtocolError(
            f"CRC mismatch: received 0x{received_crc:04X}, "
            f"calculated 0x{calculated_crc:04X}"
        )


def decode_bcd(data: bytes) -> int:
    """Decode big-endian packed BCD bytes into a non-negative integer."""
    value = 0
    for byte in data:
        high = (byte >> 4) & 0x0F
        low = byte & 0x0F
        if high > 9 or low > 9:
            raise MercuryProtocolError(f"Invalid BCD byte: 0x{byte:02X}")
        value = value * 100 + high * 10 + low
    return value


def encode_bcd(value: int, length: int) -> bytes:
    """Encode a non-negative integer into ``length`` big-endian packed BCD bytes."""
    if value < 0:
        raise MercuryProtocolError(f"Cannot encode negative BCD value: {value}")
    digits = f"{value:0{length * 2}d}"
    if len(digits) > length * 2:
        raise MercuryProtocolError(
            f"Value {value} overflows {length}-byte BCD representation"
        )
    return bytes(
        (int(digits[i]) << 4) | int(digits[i + 1]) for i in range(0, length * 2, 2)
    )
