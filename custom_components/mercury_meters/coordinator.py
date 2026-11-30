"""DataUpdateCoordinator for Mercury Power Meters."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import BaseMercuryClient
from .const import (
    CONF_SERIAL_NUMBER,
    CONF_TARIFF_OFFSETS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .device_specs import MeterSpec
from .exceptions import MercuryAuthError, MercuryError
from .protocol_common import DeviceInfoData, MeterData

if TYPE_CHECKING:
    from . import MercuryConfigEntry

_LOGGER = logging.getLogger(__name__)


class MercuryCoordinator(DataUpdateCoordinator[MeterData]):
    """Coordinator that polls a single Mercury meter subentry."""

    config_entry: MercuryConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MercuryConfigEntry,
        subentry: ConfigSubentry,
        client: BaseMercuryClient,
    ) -> None:
        """Initialize Mercury meter coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{client.spec.model_name} {subentry.title}",
            update_interval=DEFAULT_SCAN_INTERVAL,
            always_update=False,
        )
        self.subentry = subentry
        self.client = client
        self.device_info_data: DeviceInfoData | None = None
        self.auth_failed = False
        raw_offsets = subentry.data.get(CONF_TARIFF_OFFSETS, {})
        self._tariff_offsets: dict[int, float] = {
            int(k): float(v) for k, v in raw_offsets.items()
        }

    @property
    def spec(self) -> MeterSpec:
        """Return declarative metadata specification for this meter."""
        return self.client.spec

    def get_tariff_offset(self, tariff: int) -> float:
        """Return configured energy offset (kWh) for ``tariff`` (1..4)."""
        return self._tariff_offsets.get(tariff, 0.0)

    @property
    def total_tariff_offset(self) -> float:
        """Return sum of configured offsets (kWh) across active meter tariffs."""
        return round(
            sum(
                self.get_tariff_offset(tariff)
                for tariff in range(1, self.client.tariffs + 1)
            ),
            4,
        )

    @callback
    def async_set_tariff_offset(self, tariff: int, offset: float) -> None:
        """Update and persist a per-tariff energy offset and notify entities."""
        rounded = round(float(offset), 4)
        self._tariff_offsets[tariff] = rounded
        serialized = {str(k): v for k, v in self._tariff_offsets.items() if v != 0.0}
        new_data = dict(self.subentry.data)
        if serialized:
            new_data[CONF_TARIFF_OFFSETS] = serialized
        else:
            new_data.pop(CONF_TARIFF_OFFSETS, None)

        self.hass.config_entries.async_update_subentry(
            self.config_entry,
            self.subentry,
            data=new_data,
        )
        self.subentry = self.config_entry.subentries[self.subentry.subentry_id]
        self.async_update_listeners()

    @property
    def serial_number(self) -> str | None:
        """Return meter serial number from live read or stored subentry metadata."""
        if self.device_info_data and self.device_info_data.serial_number:
            return self.device_info_data.serial_number
        stored = self.subentry.data.get(CONF_SERIAL_NUMBER)
        return str(stored) if stored else None

    @property
    def sw_version(self) -> str | None:
        """Return meter firmware version if read."""
        if self.device_info_data is None:
            return None
        return self.device_info_data.firmware_version

    @property
    def device_identifier(self) -> str:
        """Return stable device identifier (hardware serial number or subentry ID)."""
        return self.serial_number or self.subentry.subentry_id

    async def _async_setup(self) -> None:
        """Read static meter metadata once during initial coordinator setup."""
        try:
            self.device_info_data = await self.client.async_read_device_info()
        except MercuryAuthError as err:
            self.auth_failed = True
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_auth",
                translation_placeholders={"name": self.subentry.title},
            ) from err
        except MercuryError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={
                    "name": self.subentry.title,
                    "error": str(err),
                },
            ) from err
        self.auth_failed = False

    @callback
    def _async_update_device_registry(self, identifier: str) -> None:
        """Update Device Registry metadata once live device info is read."""
        if self.device_info_data is None:
            return
        dev_reg = dr.async_get(self.hass)
        device = dev_reg.async_get_device(identifiers={(DOMAIN, identifier)})
        if device is None:
            return
        dev_reg.async_update_device(
            device.id,
            sw_version=self.sw_version,
            serial_number=self.serial_number,
        )

    async def _async_update_data(self) -> MeterData:
        """Fetch latest readings from the Mercury meter."""
        try:
            if self.device_info_data is None:
                existing_id = self.device_identifier
                self.device_info_data = await self.client.async_read_device_info()
                self._async_update_device_registry(existing_id)
            data = await self.client.async_poll()
        except MercuryAuthError as err:
            self.auth_failed = True
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_auth",
                translation_placeholders={"name": self.subentry.title},
            ) from err
        except MercuryError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={
                    "name": self.subentry.title,
                    "error": str(err),
                },
            ) from err
        self.auth_failed = False
        return data
