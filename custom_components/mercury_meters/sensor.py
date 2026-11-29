"""Sensor platform for the Mercury Power Meters integration."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import MercuryConfigEntry
from .coordinator import MercuryCoordinator
from .device_specs import MercurySensorEntityDescription
from .entity import MercuryEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MercuryConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Mercury sensors dynamically from each meter's declarative spec."""
    del hass
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        tariffs = coordinator.client.tariffs
        async_add_entities(
            (
                MercurySensorEntity(coordinator, description)
                for description in coordinator.spec.sensors
                if description.tariff is None or description.tariff <= tariffs
            ),
            config_subentry_id=subentry_id,
        )


class MercurySensorEntity(MercuryEntity, SensorEntity):
    """Representation of a Mercury meter sensor entity."""

    entity_description: MercurySensorEntityDescription

    def __init__(
        self,
        coordinator: MercuryCoordinator,
        description: MercurySensorEntityDescription,
    ) -> None:
        """Initialize Mercury sensor entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.device_identifier}_{description.key}"

    @property
    def native_value(self) -> StateType:
        """Return the current sensor reading with any configured tariff offset."""
        if self.coordinator.data is None:
            return None
        value = self.coordinator.data.get(self.entity_description.key)
        if value is None:
            return None
        offset_source = self.entity_description.offset_source
        if offset_source == "total":
            offset = self.coordinator.total_tariff_offset
            if offset:
                return round(float(value) + offset, 4)
        elif offset_source == "tariff" and self.entity_description.tariff is not None:
            offset = self.coordinator.get_tariff_offset(self.entity_description.tariff)
            if offset:
                return round(float(value) + offset, 4)
        return value
