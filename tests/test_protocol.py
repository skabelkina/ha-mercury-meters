"""Unit tests for shared, Protocol v1 (M200/206), and Protocol v2 (Unified) layers."""

from __future__ import annotations

import struct

import pytest

from custom_components.mercury_meters.exceptions import (
    MercuryAuthError,
    MercuryProtocolError,
)
from custom_components.mercury_meters.protocol_common import (
    calculate_crc16,
    decode_bcd,
    encode_bcd,
)
from custom_components.mercury_meters.protocol_v1 import (
    V1Command,
    V1ParamId,
    build_v1_frame,
    decode_v1_active_tariff,
    decode_v1_battery_voltage,
    decode_v1_cos_and_apparent,
    decode_v1_energy_4t,
    decode_v1_grid_extra,
    decode_v1_manufacture_date,
    decode_v1_operating_time,
    decode_v1_reactive_power,
    decode_v1_serial,
    decode_v1_uip,
    decode_v1_variant,
    decode_v1_version,
    validate_v1_response,
)
from custom_components.mercury_meters.protocol_v2 import (
    SIGN_BIT_ACTIVE_POWER,
    SIGN_BIT_REACTIVE_POWER,
    UNAVAILABLE_2B,
    UNAVAILABLE_3B,
    UNAVAILABLE_4B,
    InstantBWRI,
    ParamId,
    PowerPeriod,
    StatusCode,
    build_check_channel,
    build_close_channel,
    build_frame,
    build_open_channel,
    build_read_energy,
    build_read_param,
    decode_3x3b,
    decode_4x3b,
    decode_4x4b,
    decode_active_tariff,
    decode_b3f,
    decode_b4f,
    decode_firmware_version,
    decode_per_phase_energy,
    decode_serial_and_date,
    decode_temperature,
    decode_thd_3x2b,
    decode_variant,
    encode_password,
    validate_response,
    validate_status_response,
)

# ---------------------------------------------------------------------------
# Shared primitives (CRC-16 & BCD)
# ---------------------------------------------------------------------------


def test_crc16_known_vectors() -> None:
    # From Appendix B of 2024 Mercury PDF: 00 00 -> 01 B0; 01 00 -> 00 20
    assert build_check_channel(0) == b"\x00\x00\x01\xb0"
    assert build_check_channel(1) == b"\x01\x00\x00\x20"
    assert calculate_crc16(b"\x01\x00") == 0x2000


def test_bcd_roundtrip_and_errors() -> None:
    assert encode_bcd(2314, 2) == b"\x23\x14"
    assert decode_bcd(b"\x23\x14") == 2314
    assert encode_bcd(12345678, 4) == b"\x12\x34\x56\x78"
    assert decode_bcd(b"\x12\x34\x56\x78") == 12345678

    with pytest.raises(MercuryProtocolError, match="Invalid BCD"):
        decode_bcd(b"\x1a")
    with pytest.raises(MercuryProtocolError, match="negative"):
        encode_bcd(-1, 2)
    with pytest.raises(MercuryProtocolError, match="overflows"):
        encode_bcd(10000, 2)


# ---------------------------------------------------------------------------
# Protocol v1 (Mercury 200 / 206)
# ---------------------------------------------------------------------------


def test_v1_frame_build_and_validate() -> None:
    req = build_v1_frame(12345678, V1Command.READ_UIP)
    assert len(req) == 7
    assert req[:5] == struct.pack(">IB", 12345678, V1Command.READ_UIP)

    resp = build_v1_frame(12345678, V1Command.READ_UIP, b"\x23\x14\x04\x25\x00\x09\x50")
    payload = validate_v1_response(resp, 12345678, V1Command.READ_UIP, 7)
    uip = decode_v1_uip(payload)
    assert uip.voltage == 231.4
    assert uip.current == 4.25
    assert uip.active_power == 950.0

    # Wrong address
    with pytest.raises(MercuryProtocolError, match="Address mismatch"):
        validate_v1_response(resp, 99999999, V1Command.READ_UIP, 7)

    # Wrong command echo
    with pytest.raises(MercuryProtocolError, match="Command mismatch"):
        validate_v1_response(resp, 12345678, V1Command.READ_ACTIVE_ENERGY, 7)

    # Bad CRC
    corrupt = resp[:-1] + bytes([resp[-1] ^ 0xFF])
    with pytest.raises(MercuryProtocolError, match="CRC mismatch"):
        validate_v1_response(corrupt, 12345678, V1Command.READ_UIP, 7)

    # Address out of bounds
    with pytest.raises(MercuryProtocolError, match="address"):
        build_v1_frame(0, V1Command.READ_UIP)


def test_v1_decoders() -> None:
    energy_payload = (
        encode_bcd(84512, 4)
        + encode_bcd(40056, 4)
        + encode_bcd(100, 4)
        + encode_bcd(0, 4)
    )
    assert decode_v1_energy_4t(energy_payload) == (845.12, 400.56, 1.0, 0.0)
    assert decode_v1_battery_voltage(b"\x03\x65") == 3.65
    assert decode_v1_active_tariff(b"\x02") == 2
    with pytest.raises(MercuryProtocolError, match="Invalid active tariff"):
        decode_v1_active_tariff(b"\x00")

    extra = decode_v1_grid_extra(b"\x50\x02\x01\x00" + b"\x00" * 6)
    assert extra.frequency == 50.02
    assert extra.active_tariff == 2

    assert decode_v1_reactive_power(b"\x00\x02\x10") == 210.0

    # Positive & negative cos(phi) + apparent power (0x86 0x02)
    cos_pos, app_pos = decode_v1_cos_and_apparent(b"\x09\x76\x00\x09\x73")
    assert cos_pos == 0.976
    assert app_pos == 973.0
    cos_neg, app_neg = decode_v1_cos_and_apparent(b"\x89\x50\x00\x10\x00")
    assert cos_neg == -0.95
    assert app_neg == 1000.0

    op = decode_v1_operating_time(b"\x01\x23\x45\x00\x01\x20")
    assert op.powered_hours == 12345
    assert op.battery_hours == 120

    assert decode_v1_version(b"\x04\x0c\x01\x02\x20\x23") == "4.12"
    assert decode_v1_serial(struct.pack(">I", 12345678)) == "12345678"
    assert decode_v1_manufacture_date(b"\x15\x06\x23") == "2023-06-15"
    assert decode_v1_variant(b"\x55\x00") == {
        "dual_current_sensor": True,
        "built_in_relay": False,
    }
    assert build_v1_frame(1, V1Command.READ_PARAM, bytes([V1ParamId.REACTIVE_POWER]))


# ---------------------------------------------------------------------------
# Protocol v2 (Unified Mercury)
# ---------------------------------------------------------------------------


def test_v2_password_encoding_hex_ascii_and_raw() -> None:
    assert encode_password("111111", "hex") == b"\x01\x01\x01\x01\x01\x01"
    assert encode_password("111111", "ascii") == b"111111"
    assert encode_password("AAAAAA", "ascii") == b"AAAAAA"
    assert encode_password("0x313131313131", "hex") == b"111111"
    assert encode_password("0x010203040506", "ascii") == b"\x01\x02\x03\x04\x05\x06"
    assert encode_password(b"\x02\x02\x02\x02\x02\x02") == b"\x02\x02\x02\x02\x02\x02"

    with pytest.raises(MercuryProtocolError):
        encode_password("12345", "hex")
    with pytest.raises(MercuryProtocolError):
        encode_password("12345", "ascii")
    with pytest.raises(MercuryProtocolError):
        encode_password("0xZZZZZZZZZZZZ", "hex")
    with pytest.raises(MercuryProtocolError):
        encode_password("0x0102", "hex")


def test_v2_frame_builders_and_status_validation() -> None:
    open_req = build_open_channel(128, encode_password("111111", "ascii"))
    assert open_req[:9] == b"\x80\x01\x01111111"
    assert len(open_req) == 11

    assert len(build_close_channel(1)) == 4
    assert len(build_read_param(1, ParamId.SERIAL_NUMBER)) == 5
    assert len(build_read_param(1, ParamId.INSTANT_VALUE, InstantBWRI.VOLTAGE)) == 6
    assert len(build_read_energy(1, PowerPeriod.RESET, tariff=0)) == 6
    assert build_read_energy(1, PowerPeriod.PER_PHASE, tariff=0)[2:4] == b"\x60\x00"

    ok_frame = build_frame(7, bytes([StatusCode.OK]))
    assert validate_status_response(ok_frame, 7) == 7
    assert validate_status_response(ok_frame, 0) == 7

    denied = build_frame(7, bytes([StatusCode.PERMISSION_DENIED]))
    with pytest.raises(MercuryAuthError) as exc_info:
        validate_status_response(denied, 7)
    assert exc_info.value.status_code == StatusCode.PERMISSION_DENIED

    illegal = build_frame(7, bytes([StatusCode.ILLEGAL_CMD]))
    with pytest.raises(MercuryProtocolError) as proto_exc:
        validate_response(illegal, 12, 7)
    assert proto_exc.value.status_code == StatusCode.ILLEGAL_CMD


def test_v2_decoders_standard_and_smart() -> None:
    # B3F: 230.15 V -> 23015 = 0x0059E7 -> [0x00, 0xE7, 0x59]
    assert decode_b3f(b"\x00\xe7\x59", 100.0) == 230.15
    assert decode_b3f(UNAVAILABLE_3B, 100.0) is None
    assert decode_b3f(b"\x80\xe7\x59", 100.0, sign_bit=SIGN_BIT_ACTIVE_POWER) == -230.15
    assert (
        decode_b3f(b"\x40\xe7\x59", 100.0, sign_bit=SIGN_BIT_REACTIVE_POWER) == -230.15
    )

    # B4F: 2672 Wh (PDF p.58 example: 00 00 70 0A -> 2.672 kWh)
    assert decode_b4f(b"\x00\x00\x70\x0a", 1000.0) == 2.672
    assert decode_b4f(UNAVAILABLE_4B, 1000.0) is None

    v3 = decode_3x3b(b"\x00\xe7\x59" * 3, 100.0)
    assert (v3.p1, v3.p2, v3.p3) == (230.15, 230.15, 230.15)

    p4 = decode_4x3b(b"\x00\xe7\x59" * 4, 100.0)
    assert p4.total == 230.15

    ev = decode_4x4b(
        b"\x00\x00\x70\x0a" + UNAVAILABLE_4B + b"\x00\x00\xe8\x03" + b"\x00" * 4
    )
    assert ev.active_plus == 2.672
    assert ev.active_minus is None
    assert ev.reactive_plus == 1.0
    assert ev.reactive_minus == 0.0

    # Per-phase active energy (0x05 0x60 0x00)
    pp = decode_per_phase_energy(b"\x00\x00\x70\x0a" * 3)
    assert (pp.p1, pp.p2, pp.p3) == (2.672, 2.672, 2.672)

    # Voltage THD (PDF p.73: C9 00 -> 201 -> 2.01%)
    thd = decode_thd_3x2b(b"\xc9\x00\x64\x00" + UNAVAILABLE_2B)
    assert thd.p1 == 2.01
    assert thd.p2 == 1.0
    assert thd.p3 is None

    # Temperature (PDF p.73: 00 18 -> 24°C, negative signed BE supported)
    assert decode_temperature(b"\x00\x18") == 24
    assert decode_temperature(struct.pack(">h", -5)) == -5
    assert decode_temperature(UNAVAILABLE_2B) is None

    # Active tariff (PDF p.79: 00 00 -> tariff 1, 00 04 -> tariff 3)
    assert decode_active_tariff(b"\x00\x00") == 1
    assert decode_active_tariff(b"\x00\x04") == 3

    # Serial/date, firmware, and variant flags (PDF p.76 example: B4 E3 C2 97 DF 58)
    assert decode_serial_and_date(bytes([23, 60, 12, 34, 15, 6, 23])) == (
        "23601234",
        "2023-06-15",
    )
    assert decode_firmware_version(bytes([9, 2, 1])) == "9.2.1"

    variant = decode_variant(bytes.fromhex("B4E3C297DF58"))
    assert variant["phases"] == 3
    assert variant["bidirectional"] is False
    assert variant["reactive_energy"] is True
    assert variant["built_in_relay"] is True
    assert variant["per_phase_energy"] is True
    assert variant["neutral_current"] is False
    assert variant["extended_archives"] is True
