"""Base entity for the Mercury Power Meters integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import MercuryCoordinator


class MercuryEntity(CoordinatorEntity[MercuryCoordinator]):
    """Base entity linked to a Mercury meter coordinator and device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MercuryCoordinator) -> None:
        """Initialize base entity with declarative device registry info."""
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_identifier)},
            manufacturer=MANUFACTURER,
            model=coordinator.spec.model_name,
            name=coordinator.subentry.title,
            sw_version=coordinator.sw_version,
            serial_number=coordinator.serial_number,
        )
