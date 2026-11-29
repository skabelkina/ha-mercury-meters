"""Standalone Unified Mercury (Protocol v2) TCP emulator.

Supports both 3-phase (230/231/234/236/238/350) and 1-phase
(150/203.2TD/204/208) Mercury meters with configurable HEX or ASCII password
encoding and smart-meter diagnostic parameters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
import struct
import sys

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from custom_components.mercury_meters.protocol_common import calculate_crc16  # noqa: E402
from custom_components.mercury_meters.protocol_v2 import (  # noqa: E402
    SIGN_BIT_ACTIVE_POWER,
    SIGN_BIT_REACTIVE_POWER,
    UNAVAILABLE_4B,
    CommandCode,
    InstantBWRI,
    ParamId,
    PasswordEncoding,
    PowerPeriod,
    StatusCode,
    build_frame,
    encode_password,
)
from emulators.base_emulator import BaseTcpEmulator  # noqa: E402

logger = logging.getLogger(__name__)


def encode_b3f(value: float, factor: float, *, sign_bit: int | None = None) -> bytes:
    """Encode a float into 3-byte Mercury v2 instantaneous format."""
    raw = round(abs(value) * factor)
    b0 = (raw >> 16) & 0x3F
    if sign_bit is not None and value < 0:
        b0 |= sign_bit
    return bytes([b0, raw & 0xFF, (raw >> 8) & 0xFF])


def encode_b4f(value: float, factor: float = 1000.0) -> bytes:
    """Encode a float energy counter into 4-byte Mercury v2 format."""
    raw = round(value * factor)
    return bytes(
        [(raw >> 16) & 0xFF, (raw >> 24) & 0xFF, raw & 0xFF, (raw >> 8) & 0xFF]
    )


@dataclass
class MercuryV2MeterState:
    """Configurable simulated measurements for a Unified Mercury (v2) meter."""

    model_label: str = "Mercury 236"
    phases: int = 3
    address: int = 1
    password: str = "111111"  # noqa: S105
    password_encoding: PasswordEncoding = "hex"  # noqa: S105
    serial_number: tuple[int, int, int, int] = (23, 60, 12, 34)
    manufacture_date: tuple[int, int, int] = (15, 6, 23)  # DD, MM, YY -> 2023-06-15
    firmware_version: tuple[int, int, int] = (9, 2, 1)

    voltage: tuple[float, float, float] = (230.15, 229.40, 231.05)
    line_voltage: tuple[float, float, float] = (398.50, 399.10, 397.80)
    current: tuple[float, float, float] = (3.250, 1.840, 4.120)
    current_neutral: float = 0.050
    power_factor: tuple[float, float, float, float] = (0.950, 0.960, 0.920, 0.970)
    frequency: float = 50.01
    phase_angles: tuple[float, float, float] = (120.00, 240.00, 120.00)
    voltage_thd: tuple[float, float, float] = (1.85, 2.01, 1.74)
    internal_temperature: int = 26
    active_tariff: int = 1
    active_power: tuple[float, float, float, float] = (2025.50, 718.20, 388.40, 918.90)
    reactive_power: tuple[float, float, float, float] = (620.10, 200.50, 165.30, 254.30)
    apparent_power: tuple[float, float, float, float] = (
        2118.40,
        745.70,
        422.10,
        950.60,
    )

    # Feature flags controlling optional commands
    support_smart_params: bool = True

    # Energy counters (kWh / kvarh): (A+, A-, R+, R-) where None -> 0xFFFFFFFF
    energy_reset_total: tuple[
        float | None, float | None, float | None, float | None
    ] = (
        1245.678,
        None,
        312.450,
        None,
    )
    energy_per_phase: tuple[float, float, float] = (410.120, 380.450, 455.108)
    energy_tariffs: dict[
        int, tuple[float | None, float | None, float | None, float | None]
    ] = field(
        default_factory=lambda: {
            1: (845.120, None, 210.100, None),
            2: (400.558, None, 102.350, None),
            3: (0.000, None, 0.000, None),
            4: (0.000, None, 0.000, None),
        }
    )
    energy_today: tuple[float | None, float | None, float | None, float | None] = (
        12.345,
        None,
        3.210,
        None,
    )
    energy_yesterday: tuple[float | None, float | None, float | None, float | None] = (
        18.920,
        None,
        4.560,
        None,
    )


class MercuryV2Emulator(BaseTcpEmulator):
    """TCP server emulating a Unified Mercury (v2) electricity meter."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9701,
        state: MercuryV2MeterState | None = None,
    ) -> None:
        """Initialize Unified Mercury TCP emulator."""
        super().__init__(host=host, port=port)
        self.state = state or MercuryV2MeterState()
        self._password_bytes = encode_password(
            self.state.password, self.state.password_encoding
        )
        self._channel_open = False

    def describe(self) -> str:
        """Return human-readable label for logging."""
        return (
            f"{self.state.model_label} emulator "
            f"(addr={self.state.address}, {self.state.phases}ph, "
            f"pass={self.state.password_encoding})"
        )

    def _status_frame(self, code: StatusCode) -> bytes:
        return build_frame(self.state.address, bytes([code]))

    def _encode_energy_vector(
        self,
        vec: tuple[float | None, float | None, float | None, float | None],
    ) -> bytes:
        out = bytearray()
        for value in vec:
            out.extend(UNAVAILABLE_4B if value is None else encode_b4f(value, 1000.0))
        return bytes(out)

    def _encode_series(
        self,
        values: tuple[float, ...],
        factor: float,
        *,
        sign_bit: int | None = None,
    ) -> bytes:
        return b"".join(encode_b3f(val, factor, sign_bit=sign_bit) for val in values)

    def _variant_bytes(self) -> bytes:
        b1 = 0xE3 | (0x10 if self.state.phases == 1 else 0x00)
        b4 = (
            0x01 if self.state.support_smart_params and self.state.phases == 3 else 0x00
        )
        b5 = (
            0x80 if self.state.support_smart_params and self.state.phases == 1 else 0x00
        )
        return bytes([0xB4, b1, 0xC2, 0x97, b4, b5])

    def _handle_open_channel(self, body: bytes) -> bytes:
        if len(body) != 7:
            return self._status_frame(StatusCode.ILLEGAL_CMD)
        access_level = body[0]
        password = body[1:7]
        if access_level != 1 or password != self._password_bytes:
            return self._status_frame(StatusCode.PERMISSION_DENIED)
        self._channel_open = True
        return self._status_frame(StatusCode.OK)

    def expected_request_len(self, header: bytes) -> int | None:
        """Determine full Mercury v2 request length from the first 2-3 bytes."""
        if len(header) < 2:
            return None
        cmd = header[1]
        if cmd in (CommandCode.TEST_CHANNEL, CommandCode.CLOSE_CHANNEL):
            return 4
        if cmd == CommandCode.OPEN_CHANNEL:
            return 11
        if cmd == CommandCode.READ_ENERGY:
            return 6
        if cmd == CommandCode.READ_PARAM:
            if len(header) < 3:
                return None
            return (
                6 if header[2] in (ParamId.INSTANT_VALUE, ParamId.INSTANT_SINGLE) else 5
            )
        return 4

    def _is_valid_request(self, frame: bytes) -> bool:
        """Check length, CRC-16, and address match per Section 1.5.4.1."""
        expected_len = self.expected_request_len(frame)
        if len(frame) < 4 or expected_len is None or len(frame) != expected_len:
            return False
        received_crc = struct.unpack("<H", frame[-2:])[0]
        if received_crc != calculate_crc16(frame[:-2]):
            logger.warning("CRC mismatch on v2 frame")
            return False
        return frame[0] in (0, self.state.address)

    def process_frame(self, frame: bytes) -> bytes | None:
        """Validate a single request frame and return the response frame (or None)."""
        if not self._is_valid_request(frame):
            return None

        cmd = frame[1]
        body = frame[2:-2]

        if cmd == CommandCode.TEST_CHANNEL:
            return self._status_frame(StatusCode.OK)
        if cmd == CommandCode.OPEN_CHANNEL:
            return self._handle_open_channel(body)
        if cmd == CommandCode.CLOSE_CHANNEL:
            self._channel_open = False
            return self._status_frame(StatusCode.OK)
        if cmd not in (CommandCode.READ_PARAM, CommandCode.READ_ENERGY):
            return None
        if not self._channel_open:
            return self._status_frame(StatusCode.CHANNEL_ISNT_OPEN)
        if cmd == CommandCode.READ_PARAM:
            return self._handle_read_param(body)
        return self._handle_read_energy(body)

    def _handle_instant_single(self, bwri: int) -> bytes | None:
        """Handle 0x08 0x11 single-value instantaneous parameter reads."""
        handlers: dict[int, bytes] = {
            InstantBWRI.VOLTAGE: encode_b3f(self.state.voltage[0], 100.0),
            InstantBWRI.CURRENT: encode_b3f(self.state.current[0], 1000.0),
            InstantBWRI.ACTIVE_POWER: encode_b3f(
                self.state.active_power[0], 100.0, sign_bit=SIGN_BIT_ACTIVE_POWER
            ),
            InstantBWRI.REACTIVE_POWER: encode_b3f(
                self.state.reactive_power[0], 100.0, sign_bit=SIGN_BIT_REACTIVE_POWER
            ),
            InstantBWRI.APPARENT_POWER: encode_b3f(self.state.apparent_power[0], 100.0),
            InstantBWRI.POWER_FACTOR: encode_b3f(self.state.power_factor[0], 1000.0),
            InstantBWRI.FREQUENCY: encode_b3f(self.state.frequency, 100.0),
        }
        if self.state.support_smart_params:
            handlers[InstantBWRI.TEMPERATURE] = struct.pack(
                ">h", self.state.internal_temperature
            )
            handlers[InstantBWRI.CURRENT_NEUTRAL] = encode_b3f(
                self.state.current_neutral, 1000.0
            )
        return handlers.get(bwri)

    def _handle_instant_multi(self, bwri: int) -> bytes | None:
        """Handle 0x08 0x16 multi-phase instantaneous parameter reads."""
        handlers: dict[int, bytes] = {
            InstantBWRI.VOLTAGE: self._encode_series(self.state.voltage, 100.0),
            InstantBWRI.CURRENT: self._encode_series(self.state.current, 1000.0),
            InstantBWRI.POWER_FACTOR: self._encode_series(
                self.state.power_factor, 1000.0
            ),
            InstantBWRI.FREQUENCY: encode_b3f(self.state.frequency, 100.0),
            InstantBWRI.PHASE_ANGLE: self._encode_series(
                self.state.phase_angles, 100.0
            ),
            InstantBWRI.ACTIVE_POWER: self._encode_series(
                self.state.active_power, 100.0, sign_bit=SIGN_BIT_ACTIVE_POWER
            ),
            InstantBWRI.REACTIVE_POWER: self._encode_series(
                self.state.reactive_power, 100.0, sign_bit=SIGN_BIT_REACTIVE_POWER
            ),
            InstantBWRI.APPARENT_POWER: self._encode_series(
                self.state.apparent_power, 100.0
            ),
        }
        if self.state.support_smart_params:
            handlers[InstantBWRI.LINE_VOLTAGE] = self._encode_series(
                self.state.line_voltage, 100.0
            )
            handlers[InstantBWRI.VOLTAGE_THD] = b"".join(
                struct.pack("<H", round(val * 100)) for val in self.state.voltage_thd
            )
        return handlers.get(bwri)

    def _handle_read_param(self, body: bytes) -> bytes:
        if len(body) < 1:
            return self._status_frame(StatusCode.ILLEGAL_CMD)

        param_id = body[0]
        if param_id == ParamId.SERIAL_NUMBER:
            payload = bytes(self.state.serial_number) + bytes(
                self.state.manufacture_date
            )
            return build_frame(self.state.address, payload)

        if param_id == ParamId.FIRMWARE_VERSION:
            return build_frame(self.state.address, bytes(self.state.firmware_version))

        if param_id == ParamId.VARIANT:
            return build_frame(self.state.address, self._variant_bytes())

        if param_id == ParamId.TARIFF_STATE:
            tariff_byte = ((self.state.active_tariff - 1) & 0x07) << 1
            return build_frame(self.state.address, bytes([0x00, tariff_byte]))

        if param_id == ParamId.INSTANT_SINGLE and len(body) >= 2:
            payload = self._handle_instant_single(body[1])
            if payload is not None:
                return build_frame(self.state.address, payload)

        if param_id == ParamId.INSTANT_VALUE and len(body) >= 2:
            payload = self._handle_instant_multi(body[1])
            if payload is not None:
                return build_frame(self.state.address, payload)

        return self._status_frame(StatusCode.ILLEGAL_CMD)

    def _handle_read_energy(self, body: bytes) -> bytes:
        if len(body) < 2:
            return self._status_frame(StatusCode.ILLEGAL_CMD)

        period = (body[0] >> 4) & 0x0F
        tariff = body[1]

        if period == PowerPeriod.RESET:
            if tariff == 0:
                vec = self.state.energy_reset_total
            elif tariff in self.state.energy_tariffs:
                vec = self.state.energy_tariffs[tariff]
            else:
                return self._status_frame(StatusCode.ILLEGAL_CMD)
            return build_frame(self.state.address, self._encode_energy_vector(vec))

        if period == PowerPeriod.TODAY:
            return build_frame(
                self.state.address, self._encode_energy_vector(self.state.energy_today)
            )

        if period == PowerPeriod.YESTERDAY:
            return build_frame(
                self.state.address,
                self._encode_energy_vector(self.state.energy_yesterday),
            )

        if period == PowerPeriod.PER_PHASE and self.state.support_smart_params:
            payload = b"".join(
                encode_b4f(v, 1000.0) for v in self.state.energy_per_phase
            )
            return build_frame(self.state.address, payload)

        return self._status_frame(StatusCode.ILLEGAL_CMD)
