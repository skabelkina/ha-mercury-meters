"""Number platform for Mercury per-tariff energy offset settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MercuryConfigEntry
from .coordinator import MercuryCoordinator
from .entity import MercuryEntity

PARALLEL_UPDATES = 0

MIN_ENERGY_OFFSET = -9_999_999.0
MAX_ENERGY_OFFSET = 9_999_999.0
ENERGY_OFFSET_STEP = 0.001


@dataclass(frozen=True, kw_only=True)
class MercuryNumberEntityDescription(NumberEntityDescription):
    """Describes a Mercury per-tariff energy offset number entity."""

    tariff: int


NUMBER_DESCRIPTIONS: tuple[MercuryNumberEntityDescription, ...] = tuple(
    MercuryNumberEntityDescription(
        key=f"energy_tariff_{tariff}_offset",
        translation_key=f"energy_tariff_{tariff}_offset",
        device_class=NumberDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        entity_category=EntityCategory.CONFIG,
        mode=NumberMode.BOX,
        native_min_value=MIN_ENERGY_OFFSET,
        native_max_value=MAX_ENERGY_OFFSET,
        native_step=ENERGY_OFFSET_STEP,
        tariff=tariff,
    )
    for tariff in range(1, 5)
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MercuryConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Mercury tariff offset number entities for each meter subentry."""
    del hass
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        tariffs = coordinator.client.tariffs
        async_add_entities(
            (
                MercuryTariffOffsetNumber(coordinator, description)
                for description in NUMBER_DESCRIPTIONS
                if description.tariff <= tariffs
            ),
            config_subentry_id=subentry_id,
        )


class MercuryTariffOffsetNumber(MercuryEntity, NumberEntity):
    """Configuration number entity for offsetting a meter's tariff energy total."""

    entity_description: MercuryNumberEntityDescription

    def __init__(
        self,
        coordinator: MercuryCoordinator,
        description: MercuryNumberEntityDescription,
    ) -> None:
        """Initialize tariff energy offset number entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.device_identifier}_{description.key}"

    @property
    def available(self) -> bool:
        """Local offset configuration remains editable even if the meter is offline."""
        return True

    @property
    def native_value(self) -> float:
        """Return the configured offset (kWh) for this tariff."""
        return self.coordinator.get_tariff_offset(self.entity_description.tariff)

    async def async_set_native_value(self, value: float) -> None:
        """Update and persist the energy offset for this tariff."""
        self.coordinator.async_set_tariff_offset(self.entity_description.tariff, value)
