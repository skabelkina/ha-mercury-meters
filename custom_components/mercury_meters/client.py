"""Polymorphic async meter clients for Mercury Protocol v1 and Protocol v2."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
import logging
from typing import Any

from homeassistant.const import CONF_ADDRESS, CONF_PASSWORD

from .const import (
    CONF_MODEL,
    CONF_PASSWORD_ENCODING,
    CONF_TARIFFS,
    DEFAULT_TARIFFS,
    PASSWORD_ENCODING_ASCII,
    PASSWORD_ENCODING_HEX,
)
from .device_specs import Capability, MeterSpec, ProtocolFamily, get_meter_spec
from .exceptions import MercuryAuthError, MercuryConnectionError, MercuryProtocolError
from .protocol_common import CRC_SIZE, DeviceInfoData, MeterData, PasswordEncoding
from .protocol_v1 import (
    V1_OVERHEAD,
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
    validate_v1_address,
    validate_v1_response,
)
from .protocol_v2 import (
    SIGN_BIT_ACTIVE_POWER,
    SIGN_BIT_REACTIVE_POWER,
    V2_ADDR_SIZE,
    EnergyVector,
    InstantBWRI,
    ParamId,
    PowerPeriod,
    StatusCode,
    build_check_channel,
    build_close_channel,
    build_open_channel,
    build_read_energy,
    build_read_param,
    decode_3x3b,
    decode_4x3b,
    decode_4x4b,
    decode_active_tariff,
    decode_b3f,
    decode_firmware_version,
    decode_per_phase_energy,
    decode_serial_and_date,
    decode_temperature,
    decode_thd_3x2b,
    decode_variant,
    encode_password,
    validate_password_format,
    validate_response,
    validate_status_response,
    validate_v2_address,
)
from .transport import MercuryTransport

_LOGGER = logging.getLogger(__name__)


class BaseMercuryClient(ABC):
    """Abstract base client for a Mercury electricity meter on a shared bus."""

    def __init__(
        self,
        *,
        transport: MercuryTransport,
        spec: MeterSpec,
        address: int,
        tariffs: int = DEFAULT_TARIFFS,
    ) -> None:
        """Initialize common meter client state."""
        self.transport = transport
        self.spec = spec
        self.address = address
        self.tariffs = tariffs
        self._unsupported: set[str] = set()

    def _mark_unsupported(self, cap_key: str) -> None:
        """Record an optional capability as unsupported to skip future polls."""
        self._unsupported.add(cap_key)
        _LOGGER.debug(
            "Optional parameter '%s' unsupported on %s addr %d",
            cap_key,
            self.spec.model_name,
            self.address,
        )

    async def async_validate_and_read_info(
        self,
    ) -> tuple[DeviceInfoData, dict[str, Any]]:
        """Validate connectivity/auth and return ``(device_info, extra_config)``."""
        return await self.async_read_device_info(), {}

    @abstractmethod
    async def async_read_device_info(self) -> DeviceInfoData:
        """Verify connectivity and read static meter metadata."""

    @abstractmethod
    async def async_poll(self) -> MeterData:
        """Poll all supported measurements in a single bus session."""


class MercuryV1Client(BaseMercuryClient):
    """Async client for Mercury 200 / 206 (Protocol v1) single-phase meters."""

    def __init__(
        self,
        *,
        transport: MercuryTransport,
        spec: MeterSpec,
        address: int,
        tariffs: int = DEFAULT_TARIFFS,
    ) -> None:
        """Initialize Mercury v1 client."""
        validate_v1_address(address)
        super().__init__(
            transport=transport, spec=spec, address=address, tariffs=tariffs
        )

    async def _async_exchange(
        self,
        cmd: V1Command,
        payload_len: int,
        params: bytes = b"",
    ) -> bytes:
        """Send a v1 request frame and validate its response payload."""
        request = build_v1_frame(self.address, cmd, params)
        response = await self.transport.async_send(request, V1_OVERHEAD + payload_len)
        return validate_v1_response(response, self.address, cmd, payload_len)

    async def _async_exchange_optional(
        self,
        cap_key: str,
        cmd: V1Command,
        payload_len: int,
        params: bytes = b"",
    ) -> bytes | None:
        """Exchange an optional v1 command, caching silent timeouts as unsupported."""
        if cap_key in self._unsupported:
            return None
        request = build_v1_frame(self.address, cmd, params)
        response = await self.transport.async_send(request, V1_OVERHEAD + payload_len)
        if not response:
            self._mark_unsupported(cap_key)
            return None
        return validate_v1_response(response, self.address, cmd, payload_len)

    async def async_read_device_info(self) -> DeviceInfoData:
        """Verify meter reachability and read static metadata in one bus session."""
        async with self.transport.session():
            serial_number: str | None = None
            firmware_version: str | None = None
            manufacture_date: str | None = None
            variant_flags: dict[str, Any] | None = None
            responded = False

            for key, cmd, size in (
                ("serial", V1Command.READ_SERIAL, 4),
                ("version", V1Command.READ_VERSION, 6),
                ("date", V1Command.READ_MANUFACTURE_DATE, 3),
                ("variant", V1Command.READ_VARIANT, 2),
            ):
                try:
                    payload = await self._async_exchange(cmd, size)
                except MercuryProtocolError as err:
                    _LOGGER.debug(
                        "Could not read v1 metadata '%s' from addr %d: %s",
                        key,
                        self.address,
                        err,
                    )
                    continue
                responded = True
                if key == "serial":
                    serial_number = decode_v1_serial(payload)
                elif key == "version":
                    firmware_version = decode_v1_version(payload)
                elif key == "date":
                    manufacture_date = decode_v1_manufacture_date(payload)
                elif key == "variant":
                    variant_flags = decode_v1_variant(payload)

            if not responded:
                # Fall back to core UIP command to verify connectivity on minimal M200
                await self._async_exchange(V1Command.READ_UIP, 7)

            return DeviceInfoData(
                network_address=self.address,
                serial_number=serial_number or str(self.address),
                manufacture_date=manufacture_date,
                firmware_version=firmware_version,
                variant_flags=variant_flags,
            )

    async def _async_poll_extended(self, data: MeterData) -> None:
        """Poll optional M200/M206 diagnostic and extended measurements."""
        await self._async_poll_v1_grid_and_power(data)
        await self._async_poll_v1_energy_and_diagnostics(data)

    async def _async_poll_v1_grid_and_power(self, data: MeterData) -> None:
        """Poll optional v1 frequency, active tariff, reactive/apparent power, and cos φ."""
        caps = self.spec.capabilities

        if Capability.FREQUENCY in caps:
            payload = await self._async_exchange_optional(
                "grid_extra", V1Command.READ_GRID_EXTRA, 10
            )
            if payload is not None:
                extra = decode_v1_grid_extra(payload)
                data["frequency"] = extra.frequency
                data["active_tariff"] = extra.active_tariff
        elif Capability.ACTIVE_TARIFF in caps:
            payload = await self._async_exchange_optional(
                "active_tariff", V1Command.READ_ACTIVE_TARIFF, 1
            )
            if payload is not None:
                data["active_tariff"] = decode_v1_active_tariff(payload)

        if Capability.REACTIVE_POWER in caps:
            payload = await self._async_exchange_optional(
                "reactive_power",
                V1Command.READ_PARAM,
                3,
                bytes([V1ParamId.REACTIVE_POWER]),
            )
            if payload is not None:
                data["reactive_power"] = decode_v1_reactive_power(payload)

        if Capability.POWER_FACTOR in caps or Capability.APPARENT_POWER in caps:
            payload = await self._async_exchange_optional(
                "cos_and_apparent",
                V1Command.READ_PARAM,
                5,
                bytes([V1ParamId.COS_AND_APPARENT_POWER]),
            )
            if payload is not None:
                cos_phi, apparent = decode_v1_cos_and_apparent(payload)
                data["power_factor"] = cos_phi
                data["apparent_power"] = apparent

    async def _async_poll_v1_energy_and_diagnostics(self, data: MeterData) -> None:
        """Poll optional v1 battery voltage, reactive energy, and operating time."""
        caps = self.spec.capabilities

        if Capability.BATTERY_VOLTAGE in caps:
            payload = await self._async_exchange_optional(
                "battery_voltage", V1Command.READ_BATTERY_VOLTAGE, 2
            )
            if payload is not None:
                data["battery_voltage"] = decode_v1_battery_voltage(payload)

        if Capability.REACTIVE_ENERGY in caps:
            payload = await self._async_exchange_optional(
                "reactive_energy", V1Command.READ_REACTIVE_ENERGY, 16
            )
            if payload is not None:
                rt1, rt2, rt3, rt4 = decode_v1_energy_4t(payload)
                data["reactive_energy_tariff_1"] = rt1
                data["reactive_energy_tariff_2"] = rt2
                data["reactive_energy_tariff_3"] = rt3
                data["reactive_energy_tariff_4"] = rt4
                data["reactive_energy_total"] = round(rt1 + rt2 + rt3 + rt4, 4)

        if Capability.OPERATING_TIME in caps:
            payload = await self._async_exchange_optional(
                "operating_time", V1Command.READ_OPERATING_TIME, 6
            )
            if payload is not None:
                op = decode_v1_operating_time(payload)
                data["operating_time"] = op.powered_hours
                data["battery_operating_time"] = op.battery_hours

    async def async_poll(self) -> MeterData:
        """Poll all supported Mercury 200/206 measurements in one bus session."""
        data: MeterData = {}
        async with self.transport.session():
            uip = decode_v1_uip(await self._async_exchange(V1Command.READ_UIP, 7))
            data["voltage"] = uip.voltage
            data["current"] = uip.current
            data["active_power"] = uip.active_power

            t1, t2, t3, t4 = decode_v1_energy_4t(
                await self._async_exchange(V1Command.READ_ACTIVE_ENERGY, 16)
            )
            data["energy_tariff_1"] = t1
            data["energy_tariff_2"] = t2
            data["energy_tariff_3"] = t3
            data["energy_tariff_4"] = t4
            data["energy_total"] = round(t1 + t2 + t3 + t4, 4)

            await self._async_poll_extended(data)

        return data


class MercuryV2Client(BaseMercuryClient):
    """Async client for Unified Mercury (Protocol v2) 1-phase & 3-phase meters."""

    def __init__(
        self,
        *,
        transport: MercuryTransport,
        spec: MeterSpec,
        address: int,
        password: str | bytes,
        password_encoding: PasswordEncoding | None = None,
        tariffs: int = DEFAULT_TARIFFS,
    ) -> None:
        """Initialize Mercury v2 client."""
        validate_v2_address(address)
        super().__init__(
            transport=transport, spec=spec, address=address, tariffs=tariffs
        )
        self._raw_password = password
        if password_encoding is not None:
            resolved_encoding: PasswordEncoding = password_encoding
        elif (
            isinstance(password, str)
            and not password.lower().startswith("0x")
            and not password.isdigit()
        ):
            resolved_encoding = PASSWORD_ENCODING_ASCII
        else:
            resolved_encoding = spec.default_password_encoding
        self.password_encoding: PasswordEncoding = resolved_encoding
        self._password_bytes = encode_password(password, self.password_encoding)

    async def _async_exchange_status(self, request: bytes) -> int:
        """Send command expecting a 1-byte status frame and return responder address."""
        response = await self.transport.async_send(request, V2_ADDR_SIZE + 1 + CRC_SIZE)
        return validate_status_response(response, self.address)

    async def _async_exchange_payload(
        self, request: bytes, payload_len: int
    ) -> tuple[int, bytes]:
        """Send command expecting ``payload_len`` payload bytes."""
        response = await self.transport.async_send(
            request, V2_ADDR_SIZE + payload_len + CRC_SIZE
        )
        return validate_response(response, payload_len, self.address)

    @asynccontextmanager
    async def _async_authenticated_session(self) -> AsyncIterator[int]:
        """Acquire bus lock, check & open Level 1 channel, and always close it."""
        async with self.transport.session():
            responder_addr = await self._async_exchange_status(
                build_check_channel(self.address)
            )
            await self._async_exchange_status(
                build_open_channel(self.address, self._password_bytes)
            )
            try:
                yield responder_addr
            finally:
                try:
                    await self._async_exchange_status(build_close_channel(self.address))
                except (MercuryConnectionError, MercuryProtocolError) as err:
                    _LOGGER.debug(
                        "Error closing channel for meter %d: %s", self.address, err
                    )

    async def async_detect_and_read_device_info(
        self,
    ) -> tuple[DeviceInfoData, PasswordEncoding]:
        """Read device info, auto-detecting HEX vs ASCII password encoding if needed."""
        try:
            info = await self.async_read_device_info()
        except MercuryAuthError:
            if (
                not isinstance(self._raw_password, str)
                or self._raw_password.lower().startswith("0x")
                or not self._raw_password.isdigit()
            ):
                raise
            alt: PasswordEncoding = (
                PASSWORD_ENCODING_ASCII
                if self.password_encoding == PASSWORD_ENCODING_HEX
                else PASSWORD_ENCODING_HEX
            )
            self.password_encoding = alt
            self._password_bytes = encode_password(self._raw_password, alt)
            info = await self.async_read_device_info()
            return info, alt
        return info, self.password_encoding

    async def async_validate_and_read_info(
        self,
    ) -> tuple[DeviceInfoData, dict[str, Any]]:
        """Validate connectivity/auth, auto-detecting password encoding if needed."""
        info, detected_enc = await self.async_detect_and_read_device_info()
        return info, {CONF_PASSWORD_ENCODING: detected_enc}

    async def _async_read_optional_meta[T](
        self,
        label: str,
        param_id: ParamId,
        payload_len: int,
        decoder: Callable[[bytes], T],
    ) -> T | None:
        """Read an optional metadata parameter, propagating auth errors."""
        try:
            _, payload = await self._async_exchange_payload(
                build_read_param(self.address, param_id), payload_len
            )
            return decoder(payload)
        except MercuryAuthError:
            raise
        except MercuryProtocolError as err:
            _LOGGER.debug(
                "Could not read %s from meter %d: %s", label, self.address, err
            )
            return None

    async def async_read_device_info(self) -> DeviceInfoData:
        """Validate channel/auth and read static meter metadata in one session."""
        async with self._async_authenticated_session() as responder_addr:
            serial_date = await self._async_read_optional_meta(
                "serial number", ParamId.SERIAL_NUMBER, 7, decode_serial_and_date
            )
            serial_number, manufacture_date = (
                serial_date if serial_date is not None else (None, None)
            )
            firmware_version = await self._async_read_optional_meta(
                "firmware version",
                ParamId.FIRMWARE_VERSION,
                3,
                decode_firmware_version,
            )
            variant_flags = await self._async_read_optional_meta(
                "variant flags", ParamId.VARIANT, 6, decode_variant
            )
            return DeviceInfoData(
                network_address=responder_addr,
                serial_number=serial_number,
                manufacture_date=manufacture_date,
                firmware_version=firmware_version,
                variant_flags=variant_flags,
            )

    async def _async_read_instant(
        self,
        bwri: InstantBWRI,
        payload_len: int,
        *,
        param_id: ParamId = ParamId.INSTANT_VALUE,
    ) -> bytes:
        """Read raw payload for an instantaneous electrical parameter."""
        _, payload = await self._async_exchange_payload(
            build_read_param(self.address, param_id, bwri),
            payload_len,
        )
        return payload

    async def _async_read_energy(
        self, period: PowerPeriod, tariff: int = 0
    ) -> EnergyVector:
        """Read four-quadrant energy counters for a period and tariff."""
        _, payload = await self._async_exchange_payload(
            build_read_energy(self.address, period, tariff=tariff),
            16,
        )
        return decode_4x4b(payload, 1000.0)

    async def _async_optional[T](
        self,
        cap_key: str,
        fn: Callable[[], Awaitable[T]],
    ) -> T | None:
        """Execute an optional v2 read, caching ``ILLEGAL_CMD`` as unsupported."""
        if cap_key in self._unsupported:
            return None
        try:
            return await fn()
        except MercuryProtocolError as err:
            if err.status_code != StatusCode.ILLEGAL_CMD:
                raise
            self._mark_unsupported(cap_key)
            return None

    async def _async_poll_single_phase_instant(self, data: MeterData) -> None:
        """Poll single-phase instantaneous parameters via 0x08 0x11."""
        single = ParamId.INSTANT_SINGLE
        data["voltage"] = decode_b3f(
            await self._async_read_instant(InstantBWRI.VOLTAGE, 3, param_id=single),
            100.0,
        )
        data["current"] = decode_b3f(
            await self._async_read_instant(InstantBWRI.CURRENT, 3, param_id=single),
            1000.0,
        )
        data["active_power"] = decode_b3f(
            await self._async_read_instant(
                InstantBWRI.ACTIVE_POWER, 3, param_id=single
            ),
            100.0,
            sign_bit=SIGN_BIT_ACTIVE_POWER,
        )
        data["apparent_power"] = decode_b3f(
            await self._async_read_instant(
                InstantBWRI.APPARENT_POWER, 3, param_id=single
            ),
            100.0,
        )
        data["power_factor"] = decode_b3f(
            await self._async_read_instant(
                InstantBWRI.POWER_FACTOR, 3, param_id=single
            ),
            1000.0,
        )
        data["frequency"] = decode_b3f(
            await self._async_read_instant(InstantBWRI.FREQUENCY, 3, param_id=single),
            100.0,
        )

        rp_payload = await self._async_optional(
            "reactive_power",
            lambda: self._async_read_instant(
                InstantBWRI.REACTIVE_POWER, 3, param_id=single
            ),
        )
        data["reactive_power"] = (
            decode_b3f(rp_payload, 100.0, sign_bit=SIGN_BIT_REACTIVE_POWER)
            if rp_payload is not None
            else None
        )

        if Capability.NEUTRAL_CURRENT in self.spec.capabilities:
            nc_payload = await self._async_optional(
                "current_neutral",
                lambda: self._async_read_instant(
                    InstantBWRI.CURRENT_NEUTRAL, 3, param_id=single
                ),
            )
            data["current_neutral"] = (
                decode_b3f(nc_payload, 1000.0) if nc_payload is not None else None
            )

    async def _async_poll_three_phase_instant(self, data: MeterData) -> None:
        """Poll three-phase instantaneous parameters via 0x08 0x16."""
        voltage = decode_3x3b(
            await self._async_read_instant(InstantBWRI.VOLTAGE, 9), 100.0
        )
        current = decode_3x3b(
            await self._async_read_instant(InstantBWRI.CURRENT, 9), 1000.0
        )
        power_factor = decode_4x3b(
            await self._async_read_instant(InstantBWRI.POWER_FACTOR, 12), 1000.0
        )
        frequency = decode_b3f(
            await self._async_read_instant(InstantBWRI.FREQUENCY, 3), 100.0
        )
        angles = decode_3x3b(
            await self._async_read_instant(InstantBWRI.PHASE_ANGLE, 9), 100.0
        )
        active_power = decode_4x3b(
            await self._async_read_instant(InstantBWRI.ACTIVE_POWER, 12),
            100.0,
            sign_bit=SIGN_BIT_ACTIVE_POWER,
        )
        apparent_power = decode_4x3b(
            await self._async_read_instant(InstantBWRI.APPARENT_POWER, 12), 100.0
        )

        data.update(
            {
                "voltage_l1": voltage.p1,
                "voltage_l2": voltage.p2,
                "voltage_l3": voltage.p3,
                "current_l1": current.p1,
                "current_l2": current.p2,
                "current_l3": current.p3,
                "active_power_total": active_power.total,
                "active_power_l1": active_power.p1,
                "active_power_l2": active_power.p2,
                "active_power_l3": active_power.p3,
                "apparent_power_total": apparent_power.total,
                "apparent_power_l1": apparent_power.p1,
                "apparent_power_l2": apparent_power.p2,
                "apparent_power_l3": apparent_power.p3,
                "power_factor_total": power_factor.total,
                "power_factor_l1": power_factor.p1,
                "power_factor_l2": power_factor.p2,
                "power_factor_l3": power_factor.p3,
                "frequency": frequency,
                "phase_angle_l1_l2": angles.p1,
                "phase_angle_l1_l3": angles.p2,
                "phase_angle_l2_l3": angles.p3,
            }
        )

        rp_payload = await self._async_optional(
            "reactive_power",
            lambda: self._async_read_instant(InstantBWRI.REACTIVE_POWER, 12),
        )
        if rp_payload is not None:
            rp = decode_4x3b(rp_payload, 100.0, sign_bit=SIGN_BIT_REACTIVE_POWER)
            data["reactive_power_total"] = rp.total
            data["reactive_power_l1"] = rp.p1
            data["reactive_power_l2"] = rp.p2
            data["reactive_power_l3"] = rp.p3

        await self._async_poll_three_phase_smart(data)

    async def _async_poll_three_phase_smart(self, data: MeterData) -> None:
        """Poll optional 3-phase smart-meter parameters (line voltage, THD, per-phase energy)."""
        caps = self.spec.capabilities

        if Capability.LINE_VOLTAGE in caps:
            lv_payload = await self._async_optional(
                "line_voltage",
                lambda: self._async_read_instant(InstantBWRI.LINE_VOLTAGE, 9),
            )
            if lv_payload is not None:
                lv = decode_3x3b(lv_payload, 100.0)
                data["line_voltage_l1_l2"] = lv.p1
                data["line_voltage_l2_l3"] = lv.p2
                data["line_voltage_l1_l3"] = lv.p3

        if Capability.VOLTAGE_THD in caps:
            thd_payload = await self._async_optional(
                "voltage_thd",
                lambda: self._async_read_instant(InstantBWRI.VOLTAGE_THD, 6),
            )
            if thd_payload is not None:
                thd = decode_thd_3x2b(thd_payload)
                data["voltage_thd_l1"] = thd.p1
                data["voltage_thd_l2"] = thd.p2
                data["voltage_thd_l3"] = thd.p3

        if Capability.PER_PHASE_ENERGY in caps:
            pp_payload = await self._async_optional(
                "per_phase_energy",
                lambda: self._async_exchange_payload(
                    build_read_energy(self.address, PowerPeriod.PER_PHASE, tariff=0),
                    12,
                ),
            )
            if pp_payload is not None:
                pp = decode_per_phase_energy(pp_payload[1], 1000.0)
                data["energy_l1"] = pp.p1
                data["energy_l2"] = pp.p2
                data["energy_l3"] = pp.p3

    async def _async_poll_energy_and_diagnostics(self, data: MeterData) -> None:
        """Poll v2 energy registers and common diagnostic parameters."""
        total_energy = await self._async_read_energy(PowerPeriod.RESET, tariff=0)
        data["energy_total"] = total_energy.active_plus
        data["energy_total_reverse"] = total_energy.active_minus
        data["reactive_energy_total"] = total_energy.reactive_plus
        data["reactive_energy_total_reverse"] = total_energy.reactive_minus

        for tariff_num in range(1, self.tariffs + 1):
            vec = await self._async_read_energy(PowerPeriod.RESET, tariff=tariff_num)
            data[f"energy_tariff_{tariff_num}"] = vec.active_plus
            data[f"reactive_energy_tariff_{tariff_num}"] = vec.reactive_plus

        for period, key in (
            (PowerPeriod.TODAY, "energy_today"),
            (PowerPeriod.YESTERDAY, "energy_yesterday"),
        ):
            vec_opt = await self._async_optional(
                key,
                lambda p=period: self._async_read_energy(p, tariff=0),
            )
            data[key] = vec_opt.active_plus if vec_opt is not None else None

        caps = self.spec.capabilities
        if Capability.TEMPERATURE in caps:
            temp_payload = await self._async_optional(
                "internal_temperature",
                lambda: self._async_read_instant(
                    InstantBWRI.TEMPERATURE, 2, param_id=ParamId.INSTANT_SINGLE
                ),
            )
            if temp_payload is not None:
                data["internal_temperature"] = decode_temperature(temp_payload)

        if Capability.ACTIVE_TARIFF in caps:
            tariff_res = await self._async_optional(
                "active_tariff",
                lambda: self._async_exchange_payload(
                    build_read_param(self.address, ParamId.TARIFF_STATE), 2
                ),
            )
            if tariff_res is not None:
                data["active_tariff"] = decode_active_tariff(tariff_res[1])

    async def async_poll(self) -> MeterData:
        """Open a single authenticated session and poll all meter metrics."""
        data: MeterData = {}
        async with self._async_authenticated_session():
            if self.spec.phases == 1:
                await self._async_poll_single_phase_instant(data)
            else:
                await self._async_poll_three_phase_instant(data)
            await self._async_poll_energy_and_diagnostics(data)
        return data


def validate_meter_password(spec: MeterSpec, password: str | None) -> None:
    """Validate password format when required by ``spec``."""
    if not spec.requires_auth:
        return
    if not password:
        raise MercuryProtocolError("Password is required for this meter model")
    validate_password_format(password)


def create_meter_client(
    transport: MercuryTransport,
    meter_data: Mapping[str, Any],
) -> BaseMercuryClient:
    """Instantiate the protocol-appropriate meter client from subentry data."""
    spec = get_meter_spec(str(meter_data[CONF_MODEL]))
    address = int(meter_data[CONF_ADDRESS])
    tariffs = int(meter_data.get(CONF_TARIFFS, DEFAULT_TARIFFS))

    if spec.protocol == ProtocolFamily.V1:
        return MercuryV1Client(
            transport=transport,
            spec=spec,
            address=address,
            tariffs=tariffs,
        )

    raw_enc = meter_data.get(CONF_PASSWORD_ENCODING)
    encoding: PasswordEncoding | None = (
        PASSWORD_ENCODING_ASCII
        if raw_enc == PASSWORD_ENCODING_ASCII
        else PASSWORD_ENCODING_HEX
        if raw_enc == PASSWORD_ENCODING_HEX
        else None
    )
    return MercuryV2Client(
        transport=transport,
        spec=spec,
        address=address,
        password=str(meter_data[CONF_PASSWORD]),
        password_encoding=encoding,
        tariffs=tariffs,
    )
