"""Shared pytest fixtures for Mercury Power Meters integration tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_ADDRESS, CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_component

from custom_components.mercury_meters.const import (
    CONF_CONNECTION_TYPE,
    CONF_MODEL,
    CONF_PASSWORD_ENCODING,
    CONF_SERIAL_NUMBER,
    CONF_TARIFFS,
    CONNECTION_TYPE_TCP,
    DOMAIN,
    PASSWORD_ENCODING_HEX,
    SUBENTRY_TYPE_METER,
)
from custom_components.mercury_meters.device_specs import (
    MeterModel,
    ProtocolFamily,
    get_meter_spec,
)
from custom_components.mercury_meters.protocol_common import DeviceInfoData, MeterData


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> None:
    """Enable loading custom integrations in all HA tests."""
    del enable_custom_integrations


@pytest.fixture(autouse=True)
def auto_mock_usb(request: pytest.FixtureRequest) -> None:
    """Mock the usb dependency in tests that instantiate HomeAssistant."""
    if "hass" in request.fixturenames:
        hass: HomeAssistant = request.getfixturevalue("hass")
        mock_component(hass, "usb")


@pytest.fixture
def sample_device_info() -> DeviceInfoData:
    """Return realistic static metadata for a Mercury 236 meter."""
    return DeviceInfoData(
        network_address=7,
        serial_number="23601234",
        manufacture_date="2023-06-15",
        firmware_version="9.2.1",
    )


@pytest.fixture
def sample_v1_device_info() -> DeviceInfoData:
    """Return realistic static metadata for a Mercury 206 meter."""
    return DeviceInfoData(
        network_address=12345678,
        serial_number="12345678",
        manufacture_date="2023-06-15",
        firmware_version="4.12",
    )


@pytest.fixture
def sample_meter_data() -> MeterData:
    """Return realistic Mercury 236 (3-phase v2) polled measurements."""
    return {
        "voltage_l1": 230.15,
        "voltage_l2": 229.40,
        "voltage_l3": 231.05,
        "line_voltage_l1_l2": 398.50,
        "line_voltage_l2_l3": 399.10,
        "line_voltage_l1_l3": 397.80,
        "current_l1": 3.25,
        "current_l2": 1.84,
        "current_l3": 4.12,
        "active_power_total": 2025.5,
        "active_power_l1": 718.2,
        "active_power_l2": 388.4,
        "active_power_l3": 918.9,
        "reactive_power_total": 620.1,
        "reactive_power_l1": 200.5,
        "reactive_power_l2": 165.3,
        "reactive_power_l3": 254.3,
        "apparent_power_total": 2118.4,
        "apparent_power_l1": 745.7,
        "apparent_power_l2": 422.1,
        "apparent_power_l3": 950.6,
        "power_factor_total": 0.95,
        "power_factor_l1": 0.96,
        "power_factor_l2": 0.92,
        "power_factor_l3": 0.97,
        "frequency": 50.01,
        "phase_angle_l1_l2": 120.0,
        "phase_angle_l1_l3": 240.0,
        "phase_angle_l2_l3": 120.0,
        "voltage_thd_l1": 1.85,
        "voltage_thd_l2": 2.01,
        "voltage_thd_l3": 1.74,
        "energy_total": 1245.678,
        "energy_total_reverse": None,
        "energy_today": 12.345,
        "energy_yesterday": 18.92,
        "energy_l1": 410.12,
        "energy_l2": 380.45,
        "energy_l3": 455.108,
        "energy_tariff_1": 845.12,
        "energy_tariff_2": 400.558,
        "reactive_energy_total": 312.45,
        "reactive_energy_total_reverse": None,
        "reactive_energy_tariff_1": 210.1,
        "reactive_energy_tariff_2": 102.35,
        "internal_temperature": 26,
        "active_tariff": 1,
    }


@pytest.fixture
def sample_v1_meter_data() -> MeterData:
    """Return realistic Mercury 206 (1-phase v1) polled measurements."""
    return {
        "voltage": 231.4,
        "current": 4.25,
        "active_power": 950.0,
        "reactive_power": 210.0,
        "apparent_power": 973.0,
        "power_factor": 0.976,
        "frequency": 50.02,
        "battery_voltage": 3.65,
        "active_tariff": 1,
        "operating_time": 12345,
        "battery_operating_time": 120,
        "energy_total": 1245.68,
        "energy_tariff_1": 845.12,
        "energy_tariff_2": 400.56,
        "energy_tariff_3": 0.0,
        "energy_tariff_4": 0.0,
        "reactive_energy_total": 312.45,
        "reactive_energy_tariff_1": 210.10,
        "reactive_energy_tariff_2": 102.35,
        "reactive_energy_tariff_3": 0.0,
        "reactive_energy_tariff_4": 0.0,
    }


def make_meter_subentry(
    *,
    model: MeterModel | str = MeterModel.MERCURY_236,
    title: str = "Main Meter",
    address: int | None = None,
    tariffs: int = 2,
    password: str = "111111",
    password_encoding: str = PASSWORD_ENCODING_HEX,
    serial_number: str | None = None,
) -> ConfigSubentryData:
    """Build a ConfigSubentryData dict for any supported Mercury meter."""
    spec = get_meter_spec(model)
    resolved_address = (
        address
        if address is not None
        else (12345678 if spec.protocol == ProtocolFamily.V1 else 7)
    )
    resolved_serial = (
        serial_number
        if serial_number is not None
        else ("12345678" if spec.protocol == ProtocolFamily.V1 else "23601234")
    )
    data: dict[str, Any] = {
        CONF_MODEL: spec.model.value,
        CONF_ADDRESS: resolved_address,
        CONF_TARIFFS: tariffs,
        CONF_SERIAL_NUMBER: resolved_serial,
    }
    if spec.requires_auth:
        data[CONF_PASSWORD] = password
        data[CONF_PASSWORD_ENCODING] = password_encoding
    return ConfigSubentryData(
        subentry_type=SUBENTRY_TYPE_METER,
        title=title,
        data=data,
        unique_id=resolved_serial,
    )


def make_tcp_entry(
    *,
    host: str = "192.168.1.50",
    port: int = 4001,
    subentries: list[ConfigSubentryData] | None = None,
) -> MockConfigEntry:
    """Build a MockConfigEntry for a TCP-to-RS485 Mercury bus."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Mercury ({host}:{port})",
        unique_id=f"tcp:{host}:{port}",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
            CONF_HOST: host,
            CONF_PORT: port,
        },
        subentries_data=subentries
        if subentries is not None
        else [make_meter_subentry()],
    )


@pytest.fixture
def mock_client_io(
    sample_device_info: DeviceInfoData,
    sample_meter_data: MeterData,
    sample_v1_device_info: DeviceInfoData,
    sample_v1_meter_data: MeterData,
) -> Generator[dict[str, AsyncMock]]:
    """Patch transport & v1/v2 client network calls for fast integration tests."""
    with (
        patch(
            "custom_components.mercury_meters.transport.MercuryTransport.async_test_connection",
            new_callable=AsyncMock,
        ) as mock_test_conn,
        patch(
            "custom_components.mercury_meters.transport.MercuryTransport.async_close",
            new_callable=AsyncMock,
        ) as mock_close,
        patch(
            "custom_components.mercury_meters.client.MercuryV2Client.async_read_device_info",
            new_callable=AsyncMock,
            return_value=sample_device_info,
        ) as mock_v2_info,
        patch(
            "custom_components.mercury_meters.client.MercuryV2Client.async_poll",
            new_callable=AsyncMock,
            return_value=sample_meter_data,
        ) as mock_v2_poll,
        patch(
            "custom_components.mercury_meters.client.MercuryV1Client.async_read_device_info",
            new_callable=AsyncMock,
            return_value=sample_v1_device_info,
        ) as mock_v1_info,
        patch(
            "custom_components.mercury_meters.client.MercuryV1Client.async_poll",
            new_callable=AsyncMock,
            return_value=sample_v1_meter_data,
        ) as mock_v1_poll,
    ):
        yield {
            "test_connection": mock_test_conn,
            "close": mock_close,
            "read_device_info": mock_v2_info,
            "poll": mock_v2_poll,
            "v1_read_device_info": mock_v1_info,
            "v1_poll": mock_v1_poll,
        }
