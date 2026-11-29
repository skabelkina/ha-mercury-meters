"""Constants for the Mercury Power Meters integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "mercury_meters"
MANUFACTURER: Final = "Incotex"

PLATFORMS: Final[list[Platform]] = [Platform.SENSOR, Platform.NUMBER]

# Fixed polling interval (per Home Assistant appropriate-polling guidelines)
DEFAULT_SCAN_INTERVAL: Final = timedelta(seconds=30)

# Connection configuration keys
CONF_CONNECTION_TYPE: Final = "connection_type"
CONNECTION_TYPE_SERIAL: Final = "serial"
CONNECTION_TYPE_TCP: Final = "tcp"
CONF_SERIAL_PORT: Final = "serial_port"
CONF_BAUDRATE: Final = "baudrate"

# Subentry type & meter configuration keys
SUBENTRY_TYPE_METER: Final = "meter"
CONF_MODEL: Final = "model"
CONF_TARIFFS: Final = "tariffs"
CONF_TARIFF_OFFSETS: Final = "tariff_offsets"
CONF_SERIAL_NUMBER: Final = "serial_number"
CONF_PASSWORD_ENCODING: Final = "password_encoding"  # noqa: S105

PASSWORD_ENCODING_HEX: Final = "hex"  # noqa: S105
PASSWORD_ENCODING_ASCII: Final = "ascii"  # noqa: S105

# Serial / TCP protocol defaults
DEFAULT_BAUDRATE: Final = 9600
SUPPORTED_BAUDRATES: Final[tuple[int, ...]] = (
    300,
    600,
    1200,
    2400,
    4800,
    9600,
    19200,
    38400,
    57600,
    115200,
)
DEFAULT_TCP_PORT: Final = 4001
DEFAULT_TIMEOUT: Final = 1.5
DEFAULT_INTER_COMMAND_DELAY: Final = 0.02

# Protocol v1 (Mercury 200 / 206) address bounds (4-byte unsigned serial address)
V1_MIN_ADDRESS: Final = 1
V1_MAX_ADDRESS: Final = 0xFFFFFFFF

# Protocol v2 (Unified Mercury 150/203/204/208/230/231/234/236/238/350) defaults
V2_DEFAULT_ADDRESS: Final = 0
V2_MIN_ADDRESS: Final = 0
V2_MAX_ADDRESS: Final = 240
ACCESS_LEVEL_USER: Final = 1
DEFAULT_PASSWORD: Final = "111111"  # noqa: S105
PASSWORD_LENGTH: Final = 6

# Common tariff bounds
DEFAULT_TARIFFS: Final = 2
MIN_TARIFFS: Final = 1
MAX_TARIFFS: Final = 4
