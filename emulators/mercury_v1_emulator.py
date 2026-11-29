"""Standalone Mercury 200 / 206 (Protocol v1) TCP emulator."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import struct
import sys

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from custom_components.mercury_meters.protocol_common import calculate_crc16, encode_bcd  # noqa: E402
from custom_components.mercury_meters.protocol_v1 import (  # noqa: E402
    V1_HEADER_SIZE,
    V1_OVERHEAD,
    V1Command,
    V1ParamId,
    build_v1_frame,
)
from emulators.base_emulator import BaseTcpEmulator  # noqa: E402

logger = logging.getLogger(__name__)


@dataclass
class MercuryV1MeterState:
    """Configurable simulated measurements for a Mercury 200 / 206 meter."""

    address: int = 12345678
    extended_m206: bool = True  # False simulates Mercury 200 subset
    firmware_version: tuple[int, int] = (4, 12)
    firmware_date: bytes = b"\x01\x02\x20\x23"
    manufacture_date: tuple[int, int, int] = (15, 6, 23)  # DD, MM, YY
    dual_current_sensor: bool = False
    built_in_relay: bool = True
    tariffs: int = 2
    active_tariff: int = 1

    voltage: float = 231.4
    current: float = 4.25
    active_power: float = 950.0
    reactive_power: float = 210.0
    apparent_power: float = 973.0
    power_factor: float = 0.976
    frequency: float = 50.02
    battery_voltage: float = 3.65
    powered_hours: int = 12345
    battery_hours: int = 120

    active_energy_tariffs: tuple[float, float, float, float] = (
        845.12,
        400.56,
        0.0,
        0.0,
    )
    reactive_energy_tariffs: tuple[float, float, float, float] = (
        210.10,
        102.35,
        0.0,
        0.0,
    )


class MercuryV1Emulator(BaseTcpEmulator):
    """TCP server emulating a Mercury 200 or 206 single-phase meter."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9702,
        state: MercuryV1MeterState | None = None,
    ) -> None:
        """Initialize Mercury v1 TCP emulator."""
        super().__init__(host=host, port=port)
        self.state = state or MercuryV1MeterState()

    def describe(self) -> str:
        """Return human-readable label for logging."""
        model = "Mercury 206" if self.state.extended_m206 else "Mercury 200"
        return f"{model} emulator (addr={self.state.address})"

    def expected_request_len(self, header: bytes) -> int | None:
        """Determine full Mercury 200/206 request length from the first 5 bytes."""
        if len(header) < V1_HEADER_SIZE:
            return None
        cmd = header[4]
        if cmd == V1Command.READ_PARAM:
            return V1_OVERHEAD + 1
        return V1_OVERHEAD

    def _reply(self, cmd: int, payload: bytes) -> bytes:
        return build_v1_frame(self.state.address, cmd, payload)

    def _encode_energy_4t(self, values: tuple[float, float, float, float]) -> bytes:
        return b"".join(encode_bcd(round(v * 100), 4) for v in values)

    def _encode_cos_and_apparent(self) -> bytes:
        cos_val = self.state.power_factor
        cos_bytes = bytearray(encode_bcd(round(abs(cos_val) * 1000), 2))
        if cos_val < 0:
            cos_bytes[0] |= 0x80
        return bytes(cos_bytes) + encode_bcd(round(self.state.apparent_power), 3)

    def _handle_core_command(self, cmd: int) -> bytes | None:
        """Handle core commands supported by both Mercury 200 and Mercury 206."""
        d, m, y = self.state.manufacture_date
        b0 = 0x55 if self.state.dual_current_sensor else 0x00
        b1 = 0x55 if self.state.built_in_relay else 0x00
        handlers: dict[int, bytes] = {
            V1Command.READ_UIP: (
                encode_bcd(round(self.state.voltage * 10), 2)
                + encode_bcd(round(self.state.current * 100), 2)
                + encode_bcd(round(self.state.active_power), 3)
            ),
            V1Command.READ_ACTIVE_ENERGY: self._encode_energy_4t(
                self.state.active_energy_tariffs
            ),
            V1Command.READ_BATTERY_VOLTAGE: encode_bcd(
                round(self.state.battery_voltage * 100), 2
            ),
            V1Command.READ_ACTIVE_TARIFF: bytes([self.state.active_tariff]),
            V1Command.READ_TARIFF_COUNT: bytes([self.state.tariffs]),
            V1Command.READ_VERSION: (
                bytes(self.state.firmware_version) + self.state.firmware_date
            ),
            V1Command.READ_SERIAL: struct.pack(">I", self.state.address),
            V1Command.READ_MANUFACTURE_DATE: (
                encode_bcd(d, 1) + encode_bcd(m, 1) + encode_bcd(y, 1)
            ),
            V1Command.READ_VARIANT: bytes([b0, b1]),
        }
        payload = handlers.get(cmd)
        return self._reply(cmd, payload) if payload is not None else None

    def _handle_extended_command(self, cmd: int, params: bytes) -> bytes | None:
        """Handle Mercury 206 extended commands."""
        if cmd == V1Command.READ_GRID_EXTRA:
            payload = (
                encode_bcd(round(self.state.frequency * 100), 2)
                + bytes([self.state.active_tariff - 1, 0x00])
                + b"\x00" * 6
            )
            return self._reply(cmd, payload)

        if cmd == V1Command.READ_REACTIVE_ENERGY:
            return self._reply(
                cmd, self._encode_energy_4t(self.state.reactive_energy_tariffs)
            )

        if cmd == V1Command.READ_OPERATING_TIME:
            payload = encode_bcd(self.state.powered_hours, 3) + encode_bcd(
                self.state.battery_hours, 3
            )
            return self._reply(cmd, payload)

        if cmd == V1Command.READ_PARAM and len(params) == 1:
            param_handlers: dict[int, bytes] = {
                V1ParamId.REACTIVE_POWER: encode_bcd(
                    round(self.state.reactive_power), 3
                ),
                V1ParamId.COS_AND_APPARENT_POWER: self._encode_cos_and_apparent(),
                V1ParamId.RELAY_STATE: bytes([0x55]),
            }
            payload = param_handlers.get(params[0])
            if payload is not None:
                return self._reply(cmd, payload)

        return None

    def process_frame(self, frame: bytes) -> bytes | None:
        """Validate a v1 request frame and return a response or None (silent drop)."""
        if len(frame) < V1_OVERHEAD:
            return None

        received_crc = struct.unpack("<H", frame[-2:])[0]
        if received_crc != calculate_crc16(frame[:-2]):
            logger.warning("CRC mismatch on v1 frame")
            return None

        addr, cmd = struct.unpack(">IB", frame[:V1_HEADER_SIZE])
        if addr != self.state.address:
            return None

        core_reply = self._handle_core_command(cmd)
        if core_reply is not None:
            return core_reply

        if not self.state.extended_m206:
            return None
        return self._handle_extended_command(cmd, frame[V1_HEADER_SIZE:-2])
