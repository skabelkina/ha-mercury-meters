"""Config flow, reconfigure, reauth, and meter subentry flow for Mercury meters."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
import os
from typing import Any

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryData,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, selector
import serial.tools.list_ports
import voluptuous as vol

from .client import create_meter_client, validate_meter_password
from .const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONF_SERIAL_NUMBER,
    CONF_SERIAL_PORT,
    CONF_TARIFF_OFFSETS,
    CONF_TARIFFS,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DEFAULT_BAUDRATE,
    DEFAULT_PASSWORD,
    DEFAULT_TARIFFS,
    DEFAULT_TCP_PORT,
    DOMAIN,
    MAX_TARIFFS,
    MIN_TARIFFS,
    SUBENTRY_TYPE_METER,
    SUPPORTED_BAUDRATES,
)
from .device_specs import MeterModel, MeterSpec, get_meter_spec
from .exceptions import (
    MercuryAuthError,
    MercuryConnectionError,
    MercuryError,
    MercuryProtocolError,
)
from .protocol_common import DeviceInfoData
from .transport import MercuryTransport

SELECTED_SUBENTRY = "subentry_id"

_PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

MODEL_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MODEL, default=MeterModel.MERCURY_236.value): (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[model.value for model in MeterModel],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="meter_model",
                )
            )
        ),
    }
)

TCP_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): cv.string,
        vol.Required(CONF_PORT, default=DEFAULT_TCP_PORT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
    }
)


def _list_serial_ports() -> list[tuple[str, str]]:
    """List local serial ports preferring persistent /dev/serial/by-id paths."""
    by_id_dir = "/dev/serial/by-id"
    realpath_to_by_id: dict[str, str] = {}
    if os.path.isdir(by_id_dir):
        for entry in os.scandir(by_id_dir):
            if entry.is_symlink():
                realpath_to_by_id[os.path.realpath(entry.path)] = entry.path

    ports: list[tuple[str, str]] = []
    for port in serial.tools.list_ports.comports():
        device = realpath_to_by_id.get(os.path.realpath(port.device), port.device)
        details = port.manufacturer or port.description or "serial"
        label = (
            f"{device} ({details}, s/n: {port.serial_number})"
            if port.serial_number
            else f"{device} ({details})"
        )
        ports.append((device, label))
    return ports


def _serial_schema(ports: list[tuple[str, str]]) -> vol.Schema:
    """Build schema for serial port configuration."""
    port_field: Any = (
        selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=dev, label=label)
                    for dev, label in ports
                ],
                custom_value=True,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        if ports
        else cv.string
    )
    baud_selector = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[str(rate) for rate in SUPPORTED_BAUDRATES],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )
    return vol.Schema(
        {
            vol.Required(CONF_SERIAL_PORT): port_field,
            vol.Required(CONF_BAUDRATE, default=str(DEFAULT_BAUDRATE)): baud_selector,
        }
    )


def _meter_schema(
    spec: MeterSpec,
    *,
    is_reconfigure: bool,
    default_address: int | None,
) -> vol.Schema:
    """Build protocol-appropriate schema for adding or reconfiguring a meter."""
    addr_key = (
        vol.Required(CONF_ADDRESS, default=default_address)
        if default_address is not None
        else vol.Required(CONF_ADDRESS)
    )
    fields: dict[Any, Any] = {
        vol.Required(CONF_NAME): cv.string,
        addr_key: selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=spec.min_address,
                max=spec.max_address,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Required(CONF_TARIFFS, default=DEFAULT_TARIFFS): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_TARIFFS,
                max=MAX_TARIFFS,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
    }
    if spec.requires_auth:
        pwd_key = (
            vol.Optional(CONF_PASSWORD)
            if is_reconfigure
            else vol.Required(CONF_PASSWORD, default=DEFAULT_PASSWORD)
        )
        fields[pwd_key] = _PASSWORD_SELECTOR
    return vol.Schema(fields)


def _bus_unique_id(conn_data: Mapping[str, Any]) -> str:
    """Compute normalized unique ID for an RS-485 bus connection."""
    if conn_data[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_SERIAL:
        return f"serial:{conn_data[CONF_SERIAL_PORT]}"
    return f"tcp:{conn_data[CONF_HOST]}:{conn_data[CONF_PORT]}"


def _bus_title(conn_data: Mapping[str, Any]) -> str:
    """Compute display title for an RS-485 bus config entry."""
    if conn_data[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_SERIAL:
        return f"Mercury ({conn_data[CONF_SERIAL_PORT]})"
    return f"Mercury ({conn_data[CONF_HOST]}:{conn_data[CONF_PORT]})"


def _default_address_for_new_meter(
    spec: MeterSpec,
    existing_subentries: Mapping[str, ConfigSubentry],
) -> int | None:
    """Choose a helpful default RS-485 address for a newly added meter."""
    if spec.broadcast_address is None:
        return None
    has_same_protocol = any(
        sub.subentry_type == SUBENTRY_TYPE_METER
        and get_meter_spec(str(sub.data[CONF_MODEL])).protocol == spec.protocol
        for sub in existing_subentries.values()
    )
    return spec.first_unicast_address if has_same_protocol else spec.broadcast_address


def _check_subentry_conflicts(
    *,
    spec: MeterSpec,
    name: str,
    address: int,
    existing_subentries: Mapping[str, ConfigSubentry],
    exclude_subentry_id: str | None = None,
) -> dict[str, str]:
    """Check name and RS-485 address conflicts against existing meters."""
    for sub_id, subentry in existing_subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_METER:
            continue
        if exclude_subentry_id is not None and sub_id == exclude_subentry_id:
            continue
        if subentry.title.strip() == name:
            return {CONF_NAME: "name_already_exists"}

        existing_spec = get_meter_spec(str(subentry.data[CONF_MODEL]))
        if existing_spec.protocol != spec.protocol:
            continue

        existing_addr = int(subentry.data[CONF_ADDRESS])
        if existing_addr == address:
            return {CONF_ADDRESS: "address_already_configured"}
        if spec.broadcast_address is not None and spec.broadcast_address in (
            existing_addr,
            address,
        ):
            return {CONF_ADDRESS: "broadcast_multiple_meters"}

    return {}


def _validate_meter_fields(
    *,
    spec: MeterSpec,
    name: str,
    address: int,
    password: str | None,
    existing_subentries: Mapping[str, ConfigSubentry],
    exclude_subentry_id: str | None = None,
) -> dict[str, str]:
    """Validate meter name, address range, password format, and bus conflicts."""
    if not name:
        return {CONF_NAME: "invalid_name"}
    if not spec.min_address <= address <= spec.max_address:
        return {CONF_ADDRESS: "invalid_address"}
    try:
        validate_meter_password(spec, password)
    except MercuryProtocolError:
        return {CONF_PASSWORD: "invalid_password"}

    return _check_subentry_conflicts(
        spec=spec,
        name=name,
        address=address,
        existing_subentries=existing_subentries,
        exclude_subentry_id=exclude_subentry_id,
    )


async def _async_validate_meter(
    transport: MercuryTransport,
    *,
    spec: MeterSpec,
    address: int,
    tariffs: int,
    password: str | None = None,
) -> tuple[DeviceInfoData | None, dict[str, Any], dict[str, str]]:
    """Test meter connectivity and auth, returning ``(info, extra_data, errors)``."""
    probe_data: dict[str, Any] = {
        CONF_MODEL: spec.model.value,
        CONF_ADDRESS: address,
        CONF_TARIFFS: tariffs,
    }
    if spec.requires_auth:
        probe_data[CONF_PASSWORD] = password or ""
    try:
        client = create_meter_client(transport, probe_data)
        info, extra_data = await client.async_validate_and_read_info()
    except MercuryAuthError:
        return None, {}, {"base": "invalid_auth"}
    except MercuryError:
        return None, {}, {"base": "cannot_connect"}
    return info, extra_data, {}


def _build_meter_data(
    *,
    spec: MeterSpec,
    address: int,
    tariffs: int,
    info: DeviceInfoData,
    password: str | None = None,
    extra_data: Mapping[str, Any] | None = None,
    existing_data: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble persisted subentry data dict for a validated meter."""
    meter_data: dict[str, Any] = {
        CONF_MODEL: spec.model.value,
        CONF_ADDRESS: address,
        CONF_TARIFFS: tariffs,
    }
    if spec.requires_auth and password is not None:
        meter_data[CONF_PASSWORD] = password
    if extra_data:
        meter_data.update(extra_data)
    if info.serial_number:
        meter_data[CONF_SERIAL_NUMBER] = info.serial_number
    elif existing_data and CONF_SERIAL_NUMBER in existing_data:
        meter_data[CONF_SERIAL_NUMBER] = existing_data[CONF_SERIAL_NUMBER]
    if existing_data and CONF_TARIFF_OFFSETS in existing_data:
        meter_data[CONF_TARIFF_OFFSETS] = dict(existing_data[CONF_TARIFF_OFFSETS])
    return meter_data


@asynccontextmanager
async def _async_transport_scope(
    transport: MercuryTransport | None,
    conn_data: Mapping[str, Any],
) -> AsyncIterator[MercuryTransport]:
    """Yield an existing live transport or open/close a temporary one."""
    if transport is not None:
        yield transport
        return
    temp = MercuryTransport.from_config(conn_data)
    try:
        yield temp
    finally:
        await temp.async_close()


async def _async_process_meter_input(
    user_input: Mapping[str, Any],
    *,
    spec: MeterSpec,
    conn_data: Mapping[str, Any],
    transport: MercuryTransport | None = None,
    existing_subentries: Mapping[str, ConfigSubentry] | None = None,
    reconfigure_subentry: ConfigSubentry | None = None,
) -> tuple[tuple[str, dict[str, Any], str] | None, dict[str, str]]:
    """Validate form input, probe meter, and build ``(name, data, unique_id)``."""
    subentries = existing_subentries or {}
    exclude_id = reconfigure_subentry.subentry_id if reconfigure_subentry else None

    name = str(user_input[CONF_NAME]).strip()
    address = int(user_input[CONF_ADDRESS])
    tariffs = int(user_input[CONF_TARIFFS])
    password: str | None = None
    if spec.requires_auth:
        raw_pwd = str(user_input.get(CONF_PASSWORD) or "")
        password = (
            raw_pwd
            if raw_pwd or reconfigure_subentry is None
            else str(reconfigure_subentry.data[CONF_PASSWORD])
        )

    errors = _validate_meter_fields(
        spec=spec,
        name=name,
        address=address,
        password=password,
        existing_subentries=subentries,
        exclude_subentry_id=exclude_id,
    )
    if errors:
        return None, errors

    async with _async_transport_scope(transport, conn_data) as active_transport:
        info, extra_data, errors = await _async_validate_meter(
            active_transport,
            spec=spec,
            address=address,
            tariffs=tariffs,
            password=password,
        )

    if errors or info is None:
        return None, errors

    unique_id = info.serial_number or f"{spec.model.value}_addr_{address}"
    if any(
        sub_id != exclude_id and sub.unique_id == unique_id
        for sub_id, sub in subentries.items()
    ):
        return None, {"base": "already_configured"}

    meter_data = _build_meter_data(
        spec=spec,
        address=address,
        tariffs=tariffs,
        info=info,
        password=password,
        extra_data=extra_data,
        existing_data=reconfigure_subentry.data if reconfigure_subentry else None,
    )
    return (name, meter_data, unique_id), {}


def _suggested_meter_values(
    *,
    spec: MeterSpec,
    user_input: Mapping[str, Any] | None,
    default_address: int | None = None,
    default_name: str | None = None,
    reconfigure_subentry: ConfigSubentry | None = None,
) -> dict[str, Any]:
    """Build suggested form values for initial, add, or reconfigure meter steps."""
    if reconfigure_subentry is not None:
        src = user_input or {}
        return {
            CONF_NAME: src.get(CONF_NAME, reconfigure_subentry.title),
            CONF_ADDRESS: src.get(
                CONF_ADDRESS, int(reconfigure_subentry.data[CONF_ADDRESS])
            ),
            CONF_TARIFFS: src.get(
                CONF_TARIFFS,
                int(reconfigure_subentry.data.get(CONF_TARIFFS, DEFAULT_TARIFFS)),
            ),
        }
    if user_input is not None:
        return dict(user_input)
    suggested: dict[str, Any] = {CONF_TARIFFS: DEFAULT_TARIFFS}
    if default_name is not None:
        suggested[CONF_NAME] = default_name
    if default_address is not None:
        suggested[CONF_ADDRESS] = default_address
    if spec.requires_auth:
        suggested[CONF_PASSWORD] = DEFAULT_PASSWORD
    return suggested


class MercuryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle initial setup, bus reconfiguration, and reauthentication."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize config flow state."""
        self._conn_data: dict[str, Any] = {}
        self._selected_model: MeterModel = MeterModel.MERCURY_236

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return supported subentry types (individual meters on the RS-485 bus)."""
        del config_entry
        return {SUBENTRY_TYPE_METER: MercuryMeterSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose between local RS-485 serial port and TCP-to-RS485 gateway."""
        del user_input
        return self.async_show_menu(
            step_id="user",
            menu_options=[CONNECTION_TYPE_SERIAL, CONNECTION_TYPE_TCP],
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Start reconfiguration of the bus connection."""
        del user_input
        return self.async_show_menu(
            step_id="user",
            menu_options=[CONNECTION_TYPE_SERIAL, CONNECTION_TYPE_TCP],
        )

    async def _async_finish_connection_step(
        self, conn_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Validate uniqueness and either update reconfigure entry or pick meter model."""
        unique_id = _bus_unique_id(conn_data)

        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            for other in self._async_current_entries():
                if other.entry_id != entry.entry_id and other.unique_id == unique_id:
                    return self.async_abort(reason="already_configured")
            return self.async_update_reload_and_abort(
                entry,
                unique_id=unique_id,
                title=_bus_title(conn_data),
                data=conn_data,
            )

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        self._conn_data = conn_data
        return await self.async_step_meter_model()

    async def _async_test_transport(
        self, conn_data: Mapping[str, Any]
    ) -> dict[str, str]:
        """Test opening serial/TCP transport, releasing live bus first on reconfigure."""
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            if entry.state == ConfigEntryState.LOADED and entry.runtime_data:
                await entry.runtime_data.transport.async_close()

        transport = MercuryTransport.from_config(conn_data)
        try:
            await transport.async_test_connection()
        except MercuryConnectionError:
            return {"base": "cannot_connect"}
        finally:
            await transport.async_close()
        return {}

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a local RS-485 serial port and baud rate."""
        errors: dict[str, str] = {}
        ports = await self.hass.async_add_executor_job(_list_serial_ports)

        if user_input is not None:
            serial_port = str(user_input[CONF_SERIAL_PORT]).strip()
            baudrate = int(user_input[CONF_BAUDRATE])
            if not serial_port:
                errors[CONF_SERIAL_PORT] = "invalid_serial_port"
            else:
                conn_data: dict[str, Any] = {
                    CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
                    CONF_SERIAL_PORT: serial_port,
                    CONF_BAUDRATE: baudrate,
                }
                errors = await self._async_test_transport(conn_data)
                if not errors:
                    return await self._async_finish_connection_step(conn_data)

        suggested: dict[str, Any] = {}
        if user_input is not None:
            suggested = dict(user_input)
        elif self.source == SOURCE_RECONFIGURE:
            entry_data = self._get_reconfigure_entry().data
            if entry_data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_SERIAL:
                suggested = {
                    CONF_SERIAL_PORT: entry_data.get(CONF_SERIAL_PORT, ""),
                    CONF_BAUDRATE: str(entry_data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
                }
        elif ports:
            suggested = {
                CONF_SERIAL_PORT: ports[0][0],
                CONF_BAUDRATE: str(DEFAULT_BAUDRATE),
            }

        return self.async_show_form(
            step_id=CONNECTION_TYPE_SERIAL,
            data_schema=self.add_suggested_values_to_schema(
                _serial_schema(ports), suggested
            ),
            errors=errors,
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a TCP-to-RS485 gateway host and port."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            if not host or any(ch.isspace() for ch in host):
                errors[CONF_HOST] = "invalid_host"
            else:
                conn_data: dict[str, Any] = {
                    CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
                    CONF_HOST: host,
                    CONF_PORT: port,
                }
                errors = await self._async_test_transport(conn_data)
                if not errors:
                    return await self._async_finish_connection_step(conn_data)

        suggested: dict[str, Any] = {}
        if user_input is not None:
            suggested = dict(user_input)
        elif self.source == SOURCE_RECONFIGURE:
            entry_data = self._get_reconfigure_entry().data
            if entry_data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TCP:
                suggested = {
                    CONF_HOST: entry_data.get(CONF_HOST, ""),
                    CONF_PORT: entry_data.get(CONF_PORT, DEFAULT_TCP_PORT),
                }

        return self.async_show_form(
            step_id=CONNECTION_TYPE_TCP,
            data_schema=self.add_suggested_values_to_schema(TCP_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_meter_model(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the model of the first Mercury meter on the bus."""
        if user_input is not None:
            self._selected_model = MeterModel(user_input[CONF_MODEL])
            return await self.async_step_meter()

        return self.async_show_form(step_id="meter_model", data_schema=MODEL_SCHEMA)

    async def async_step_meter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the initial Mercury meter on the RS-485 bus."""
        spec = get_meter_spec(self._selected_model)
        errors: dict[str, str] = {}

        if user_input is not None:
            result, errors = await _async_process_meter_input(
                user_input, spec=spec, conn_data=self._conn_data
            )
            if result is not None:
                name, meter_data, unique_id = result
                subentry = ConfigSubentryData(
                    subentry_type=SUBENTRY_TYPE_METER,
                    title=name,
                    data=meter_data,
                    unique_id=unique_id,
                )
                return self.async_create_entry(
                    title=_bus_title(self._conn_data),
                    data=self._conn_data,
                    subentries=[subentry],
                )

        default_addr = _default_address_for_new_meter(spec, {})
        suggested = _suggested_meter_values(
            spec=spec,
            user_input=user_input,
            default_address=default_addr,
            default_name=spec.model_name,
        )
        return self.async_show_form(
            step_id="meter",
            data_schema=self.add_suggested_values_to_schema(
                _meter_schema(spec, is_reconfigure=False, default_address=default_addr),
                suggested,
            ),
            errors=errors,
            description_placeholders={"model": spec.model_name},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when a meter rejects its password."""
        del entry_data
        return await self.async_step_reauth_confirm()

    async def _async_validate_reauth_password(
        self,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        password: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Validate a new password for a meter during reauthentication."""
        spec = get_meter_spec(str(subentry.data[CONF_MODEL]))
        try:
            validate_meter_password(spec, password)
        except MercuryProtocolError:
            return {}, {CONF_PASSWORD: "invalid_password"}

        address = int(subentry.data[CONF_ADDRESS])
        tariffs = int(subentry.data.get(CONF_TARIFFS, DEFAULT_TARIFFS))

        runtime_data = getattr(entry, "runtime_data", None)
        live_transport = (
            runtime_data.transport
            if entry.state == ConfigEntryState.LOADED and runtime_data is not None
            else None
        )
        async with _async_transport_scope(
            live_transport, entry.data
        ) as active_transport:
            _, extra_data, errors = await _async_validate_meter(
                active_transport,
                spec=spec,
                address=address,
                tariffs=tariffs,
                password=password,
            )
        return extra_data, errors

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt user to update the password for an authenticated meter on this bus."""
        entry = self._get_reauth_entry()
        meters = {
            sub_id: sub
            for sub_id, sub in entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_METER
            and get_meter_spec(str(sub.data[CONF_MODEL])).requires_auth
        }
        if not meters:
            return self.async_abort(reason="no_meters_configured")

        default_sub_id = self._default_reauth_subentry_id(entry, meters)
        errors: dict[str, str] = {}

        if user_input is not None:
            target_id = (
                str(user_input[SELECTED_SUBENTRY])
                if len(meters) > 1
                else default_sub_id
            )
            subentry = meters[target_id]
            password = str(user_input[CONF_PASSWORD])

            extra_data, errors = await self._async_validate_reauth_password(
                entry, subentry, password
            )
            if not errors:
                changed = self.hass.config_entries.async_update_subentry(
                    entry,
                    subentry,
                    data={
                        **subentry.data,
                        CONF_PASSWORD: password,
                        **extra_data,
                    },
                )
                if not entry.update_listeners or not changed:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        schema_fields: dict[Any, Any] = {}
        if len(meters) > 1:
            schema_fields[vol.Required(SELECTED_SUBENTRY, default=default_sub_id)] = (
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=sub_id, label=sub.title)
                            for sub_id, sub in meters.items()
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            )
        schema_fields[vol.Required(CONF_PASSWORD)] = _PASSWORD_SELECTOR

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(schema_fields),
            errors=errors,
            description_placeholders={
                CONF_NAME: meters[default_sub_id].title
                if len(meters) == 1
                else entry.title
            },
        )

    @staticmethod
    def _default_reauth_subentry_id(
        entry: ConfigEntry,
        meters: Mapping[str, ConfigSubentry],
    ) -> str:
        """Select the meter that recorded an auth failure, or fall back to the first."""
        runtime_data = getattr(entry, "runtime_data", None)
        if runtime_data is not None:
            for sub_id, coord in runtime_data.coordinators.items():
                if coord.auth_failed and sub_id in meters:
                    return sub_id
        return next(iter(meters))


class MercuryMeterSubentryFlow(ConfigSubentryFlow):
    """Handle adding and reconfiguring individual Mercury meters on a bus."""

    def __init__(self) -> None:
        """Initialize subentry flow state."""
        super().__init__()
        self._selected_model: MeterModel = MeterModel.MERCURY_236

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Select the model for a new Mercury meter on this RS-485 bus."""
        entry = self._get_entry()
        if entry.state != ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        if user_input is not None:
            self._selected_model = MeterModel(user_input[CONF_MODEL])
            return await self.async_step_meter()

        return self.async_show_form(step_id="user", data_schema=MODEL_SCHEMA)

    async def async_step_meter(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Configure and add a new Mercury meter subentry to the RS-485 bus."""
        entry = self._get_entry()
        if entry.state != ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        spec = get_meter_spec(self._selected_model)
        errors: dict[str, str] = {}

        if user_input is not None:
            result, errors = await _async_process_meter_input(
                user_input,
                spec=spec,
                conn_data=entry.data,
                transport=entry.runtime_data.transport,
                existing_subentries=entry.subentries,
            )
            if result is not None:
                name, meter_data, unique_id = result
                return self.async_create_entry(
                    title=name, data=meter_data, unique_id=unique_id
                )

        default_addr = _default_address_for_new_meter(spec, entry.subentries)
        suggested = _suggested_meter_values(
            spec=spec, user_input=user_input, default_address=default_addr
        )
        return self.async_show_form(
            step_id="meter",
            data_schema=self.add_suggested_values_to_schema(
                _meter_schema(spec, is_reconfigure=False, default_address=default_addr),
                suggested,
            ),
            errors=errors,
            description_placeholders={"model": spec.model_name},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Reconfigure an existing Mercury meter subentry."""
        entry = self._get_entry()
        if entry.state != ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        subentry = self._get_reconfigure_subentry()
        spec = get_meter_spec(str(subentry.data[CONF_MODEL]))
        errors: dict[str, str] = {}

        if user_input is not None:
            result, errors = await _async_process_meter_input(
                user_input,
                spec=spec,
                conn_data=entry.data,
                transport=entry.runtime_data.transport,
                existing_subentries=entry.subentries,
                reconfigure_subentry=subentry,
            )
            if result is not None:
                name, meter_data, new_unique_id = result
                return self.async_update_and_abort(
                    entry,
                    subentry,
                    title=name,
                    data=meter_data,
                    unique_id=new_unique_id,
                )

        suggested = _suggested_meter_values(
            spec=spec, user_input=user_input, reconfigure_subentry=subentry
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _meter_schema(
                    spec,
                    is_reconfigure=True,
                    default_address=int(subentry.data[CONF_ADDRESS]),
                ),
                suggested,
            ),
            errors=errors,
            description_placeholders={"model": spec.model_name},
        )
