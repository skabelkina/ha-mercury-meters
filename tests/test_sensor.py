"""Tests for Mercury Power Meters sensor platform across 3-phase and 1-phase models."""

from __future__ import annotations

from unittest.mock import AsyncMock

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.mercury_meters.const import DOMAIN
from custom_components.mercury_meters.device_specs import MeterModel
from custom_components.mercury_meters.exceptions import MercuryConnectionError
from tests.conftest import make_meter_subentry, make_tcp_entry


async def test_three_phase_v2_sensor_entities_and_smart_diagnostics(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_236, title="Main Meter", address=7, tariffs=2
            )
        ]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "23601234"), entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "Incotex"
    assert device.model == "Mercury 236"
    assert device.sw_version == "9.2.1"
    assert device.serial_number == "23601234"

    voltage = hass.states.get("sensor.main_meter_voltage_l1")
    assert voltage is not None
    assert voltage.state == "230.15"
    assert voltage.attributes["device_class"] == SensorDeviceClass.VOLTAGE
    assert voltage.attributes["state_class"] == SensorStateClass.MEASUREMENT

    energy_total = hass.states.get("sensor.main_meter_total_active_energy")
    assert energy_total is not None
    assert energy_total.state == "1245.678"
    assert energy_total.attributes["state_class"] == SensorStateClass.TOTAL_INCREASING

    angle_l1_l2 = hass.states.get("sensor.main_meter_phase_angle_l1_l2")
    assert angle_l1_l2 is not None
    assert angle_l1_l2.state == "120.0"

    ent_reg = er.async_get(hass)
    # Tariffs 1 and 2 exist; tariffs 3 and 4 do not
    assert (
        ent_reg.async_get_entity_id("sensor", DOMAIN, "23601234_energy_tariff_2")
        is not None
    )
    assert (
        ent_reg.async_get_entity_id("sensor", DOMAIN, "23601234_energy_tariff_3")
        is None
    )

    # Smart/diagnostic sensors exist and are disabled by default
    for key in (
        "apparent_power_total",
        "line_voltage_l1_l2",
        "voltage_thd_l1",
        "energy_l1",
        "internal_temperature",
        "active_tariff",
    ):
        ent_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"23601234_{key}")
        assert ent_id is not None, f"Missing entity for {key}"
        ent = ent_reg.async_get(ent_id)
        assert ent is not None
        assert ent.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    # Enable energy_yesterday and verify it has NO state_class (avoids negative LTS deltas)
    yday_id = ent_reg.async_get_entity_id("sensor", DOMAIN, "23601234_energy_yesterday")
    assert yday_id is not None
    ent_reg.async_update_entity(yday_id, disabled_by=None)
    temp_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, "23601234_internal_temperature"
    )
    assert temp_id is not None
    ent_reg.async_update_entity(temp_id, disabled_by=None)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    energy_yesterday = hass.states.get(yday_id)
    assert energy_yesterday is not None
    assert energy_yesterday.state == "18.92"
    assert "state_class" not in energy_yesterday.attributes

    temp_state = hass.states.get(temp_id)
    assert temp_state is not None
    assert temp_state.state == "26"


async def test_single_phase_v1_mercury_206_sensors(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_206,
                title="Apartment",
                address=12345678,
                tariffs=2,
            )
        ]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "12345678"), entry.entry_id
    )
    assert device is not None
    assert device.model == "Mercury 206"
    assert device.sw_version == "4.12"

    assert hass.states.get("sensor.apartment_voltage").state == "231.4"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_current").state == "4.25"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_active_power").state == "950.0"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_power_factor").state == "0.976"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_frequency").state == "50.02"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_battery_voltage").state == "3.65"  # type: ignore[union-attr]
    assert hass.states.get("sensor.apartment_total_active_energy").state == "1245.68"  # type: ignore[union-attr]

    # No 3-phase entities created for a single-phase meter
    ent_reg = er.async_get(hass)
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "12345678_voltage_l1") is None
    assert (
        ent_reg.async_get_entity_id("sensor", DOMAIN, "12345678_operating_time")
        is not None
    )


async def test_unsupported_register_is_unknown_and_poll_error_is_unavailable(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    rev_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, "23601234_energy_total_reverse"
    )
    assert rev_id is not None
    ent_reg.async_update_entity(rev_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    rev_state = hass.states.get(rev_id)
    assert rev_state is not None
    assert rev_state.state == STATE_UNKNOWN

    mock_client_io["poll"].side_effect = MercuryConnectionError("bus down")
    coordinator = next(iter(entry.runtime_data.coordinators.values()))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    voltage = hass.states.get("sensor.main_meter_voltage_l1")
    assert voltage is not None
    assert voltage.state == STATE_UNAVAILABLE
