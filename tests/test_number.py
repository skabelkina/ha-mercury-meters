"""Tests for Mercury per-tariff energy offset configuration numbers."""

from __future__ import annotations

from unittest.mock import AsyncMock

from homeassistant.components.number import (
    ATTR_MODE,
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
    NumberDeviceClass,
    NumberMode,
)
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_ADDRESS,
    CONF_NAME,
    EntityCategory,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.mercury_meters.const import (
    CONF_TARIFF_OFFSETS,
    CONF_TARIFFS,
    DOMAIN,
    SUBENTRY_TYPE_METER,
)
from custom_components.mercury_meters.device_specs import MeterModel
from tests.conftest import make_meter_subentry, make_tcp_entry


async def test_tariff_offset_numbers_applied_live_on_v2_and_v1_meters(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    entry = make_tcp_entry(
        subentries=[
            make_meter_subentry(
                model=MeterModel.MERCURY_236, title="Main Meter", address=7, tariffs=2
            ),
            make_meter_subentry(
                model=MeterModel.MERCURY_206,
                title="Garage",
                address=12345678,
                tariffs=2,
            ),
        ]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    t1_offset_id = ent_reg.async_get_entity_id(
        NUMBER_DOMAIN, DOMAIN, "23601234_energy_tariff_1_offset"
    )
    t2_offset_id = ent_reg.async_get_entity_id(
        NUMBER_DOMAIN, DOMAIN, "23601234_energy_tariff_2_offset"
    )
    v1_t1_offset_id = ent_reg.async_get_entity_id(
        NUMBER_DOMAIN, DOMAIN, "12345678_energy_tariff_1_offset"
    )
    assert t1_offset_id is not None
    assert t2_offset_id is not None
    assert v1_t1_offset_id is not None
    assert (
        ent_reg.async_get_entity_id(
            NUMBER_DOMAIN, DOMAIN, "23601234_energy_tariff_3_offset"
        )
        is None
    )

    t1_entry = ent_reg.async_get(t1_offset_id)
    assert t1_entry is not None
    assert t1_entry.entity_category is EntityCategory.CONFIG

    t1_offset_state = hass.states.get(t1_offset_id)
    assert t1_offset_state is not None
    assert t1_offset_state.state == "0.0"
    assert t1_offset_state.attributes[ATTR_MODE] == NumberMode.BOX
    assert t1_offset_state.attributes["device_class"] == NumberDeviceClass.ENERGY
    assert (
        t1_offset_state.attributes["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
    )

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: t1_offset_id, ATTR_VALUE: 1000.5},
        blocking=True,
    )
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: t2_offset_id, ATTR_VALUE: -50.25},
        blocking=True,
    )
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: v1_t1_offset_id, ATTR_VALUE: 100.0},
        blocking=True,
    )
    await hass.async_block_till_done()

    # Transport must NOT have been closed/reloaded for offset updates
    assert mock_client_io["close"].await_count == 0

    assert hass.states.get("sensor.main_meter_energy_tariff_1").state == "1845.62"  # type: ignore[union-attr]
    assert hass.states.get("sensor.main_meter_energy_tariff_2").state == "350.308"  # type: ignore[union-attr]
    assert hass.states.get("sensor.main_meter_total_active_energy").state == "2195.928"  # type: ignore[union-attr]
    assert hass.states.get("sensor.main_meter_today_energy").state == "12.345"  # type: ignore[union-attr]

    # v1 Mercury 206 offsets applied live as well
    assert hass.states.get("sensor.garage_energy_tariff_1").state == "945.12"  # type: ignore[union-attr]
    assert hass.states.get("sensor.garage_total_active_energy").state == "1345.68"  # type: ignore[union-attr]

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.main_meter_total_active_energy").state == "2195.928"  # type: ignore[union-attr]
    assert hass.states.get("sensor.garage_total_active_energy").state == "1345.68"  # type: ignore[union-attr]

    # Resetting offset to 0 removes it from stored subentry data
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: v1_t1_offset_id, ATTR_VALUE: 0.0},
        blocking=True,
    )
    await hass.async_block_till_done()

    garage_sub = next(sub for sub in entry.subentries.values() if sub.title == "Garage")
    assert CONF_TARIFF_OFFSETS not in garage_sub.data


async def test_tariff_offsets_preserved_across_subentry_reconfigure(
    hass: HomeAssistant,
    mock_client_io: dict[str, AsyncMock],
) -> None:
    del mock_client_io
    entry = make_tcp_entry(
        subentries=[make_meter_subentry(title="Main Meter", address=7, tariffs=2)]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    t1_offset_id = ent_reg.async_get_entity_id(
        NUMBER_DOMAIN, DOMAIN, "23601234_energy_tariff_1_offset"
    )
    assert t1_offset_id is not None

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: t1_offset_id, ATTR_VALUE: 250.0},
        blocking=True,
    )
    await hass.async_block_till_done()

    subentry_id = next(iter(entry.subentries))
    reconf = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_METER),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id},
    )
    reconf = await hass.config_entries.subentries.async_configure(
        reconf["flow_id"],
        {CONF_NAME: "Renamed Meter", CONF_ADDRESS: 7, CONF_TARIFFS: 3},
    )
    assert reconf["type"] is FlowResultType.ABORT
    assert reconf["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert entry.subentries[subentry_id].data[CONF_TARIFF_OFFSETS] == {"1": 250.0}
    assert hass.states.get(t1_offset_id).state == "250.0"  # type: ignore[union-attr]
