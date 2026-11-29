"""Declarative device type and sensor metadata registry for Mercury meters."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactiveEnergy,
    UnitOfReactivePower,
    UnitOfTemperature,
    UnitOfTime,
)

from .const import (
    PASSWORD_ENCODING_ASCII,
    PASSWORD_ENCODING_HEX,
    V1_MAX_ADDRESS,
    V1_MIN_ADDRESS,
    V2_DEFAULT_ADDRESS,
    V2_MAX_ADDRESS,
    V2_MIN_ADDRESS,
)
from .protocol_common import PasswordEncoding


class ProtocolFamily(StrEnum):
    """Wire protocol family implemented by a Mercury meter."""

    V1 = "v1"  # Mercury 200 / 206 (4-byte address, stateless, BCD)
    V2 = "v2"  # Unified Mercury (1-byte address, Level 1 auth, binary)


class MeterModel(StrEnum):
    """Supported Incotex Mercury electricity meter models."""

    MERCURY_200 = "mercury_200"
    MERCURY_206 = "mercury_206"
    MERCURY_150 = "mercury_150"
    MERCURY_203_2TD = "mercury_203_2td"
    MERCURY_204 = "mercury_204"
    MERCURY_208 = "mercury_208"
    MERCURY_230 = "mercury_230"
    MERCURY_231 = "mercury_231"
    MERCURY_234 = "mercury_234"
    MERCURY_236 = "mercury_236"
    MERCURY_238 = "mercury_238"
    MERCURY_350 = "mercury_350"


class Capability(StrEnum):
    """Optional or protocol-specific measurement capabilities."""

    REACTIVE_POWER = "reactive_power"
    APPARENT_POWER = "apparent_power"
    POWER_FACTOR = "power_factor"
    FREQUENCY = "frequency"
    PHASE_ANGLES = "phase_angles"
    LINE_VOLTAGE = "line_voltage"
    VOLTAGE_THD = "voltage_thd"
    TEMPERATURE = "temperature"
    NEUTRAL_CURRENT = "neutral_current"
    PERIOD_ENERGY = "period_energy"
    REVERSE_ENERGY = "reverse_energy"
    REACTIVE_ENERGY = "reactive_energy"
    PER_PHASE_ENERGY = "per_phase_energy"
    ACTIVE_TARIFF = "active_tariff"
    BATTERY_VOLTAGE = "battery_voltage"
    OPERATING_TIME = "operating_time"


@dataclass(frozen=True, kw_only=True)
class MercurySensorEntityDescription(SensorEntityDescription):
    """Describes a Mercury sensor entity."""

    tariff: int | None = None
    offset_source: Literal["total", "tariff"] | None = None


# ---------------------------------------------------------------------------
# Reusable sensor description factories
# ---------------------------------------------------------------------------


def _voltage_sensor(
    key: str,
    *,
    enabled: bool = True,
    entity_category: EntityCategory | None = None,
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
        entity_category=entity_category,
    )


def _current_sensor(
    key: str,
    *,
    enabled: bool = True,
    entity_category: EntityCategory | None = None,
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
        entity_registry_enabled_default=enabled,
        entity_category=entity_category,
    )


def _active_power_sensor(
    key: str, *, enabled: bool = True, translation_key: str | None = None
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=translation_key or key,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
    )


def _apparent_power_sensor(
    key: str, *, enabled: bool = False, translation_key: str | None = None
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=translation_key or key,
        device_class=SensorDeviceClass.APPARENT_POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
    )


def _reactive_power_sensor(
    key: str, *, enabled: bool = False, translation_key: str | None = None
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=translation_key or key,
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
    )


def _power_factor_sensor(
    key: str, *, enabled: bool = True, translation_key: str | None = None
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=translation_key or key,
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
    )


def _energy_sensor(
    key: str,
    *,
    enabled: bool = True,
    state_class: SensorStateClass | None = SensorStateClass.TOTAL_INCREASING,
    tariff: int | None = None,
    offset_source: Literal["total", "tariff"] | None = None,
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.ENERGY,
        state_class=state_class,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
        tariff=tariff,
        offset_source=offset_source,
    )


def _reactive_energy_sensor(
    key: str,
    *,
    enabled: bool = False,
    tariff: int | None = None,
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.REACTIVE_ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
        suggested_display_precision=2,
        entity_registry_enabled_default=enabled,
        tariff=tariff,
    )


def _phase_angle_sensor(key: str) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=DEGREE,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
    )


def _thd_sensor(key: str) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        entity_registry_enabled_default=False,
    )


def _duration_hours_sensor(
    key: str, *, enabled: bool = False
) -> MercurySensorEntityDescription:
    return MercurySensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        entity_registry_enabled_default=enabled,
    )


# ---------------------------------------------------------------------------
# Composable sensor groups
# ---------------------------------------------------------------------------

FREQUENCY_SENSOR = MercurySensorEntityDescription(
    key="frequency",
    translation_key="frequency",
    device_class=SensorDeviceClass.FREQUENCY,
    state_class=SensorStateClass.MEASUREMENT,
    native_unit_of_measurement=UnitOfFrequency.HERTZ,
    suggested_display_precision=2,
)

TEMPERATURE_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    MercurySensorEntityDescription(
        key="internal_temperature",
        translation_key="internal_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
    ),
)

ACTIVE_TARIFF_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    MercurySensorEntityDescription(
        key="active_tariff",
        translation_key="active_tariff",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)

SINGLE_PHASE_CORE_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _voltage_sensor("voltage"),
    _current_sensor("current"),
    _active_power_sensor("active_power"),
)

SINGLE_PHASE_EXTENDED_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _apparent_power_sensor("apparent_power"),
    _reactive_power_sensor("reactive_power"),
    _power_factor_sensor("power_factor"),
    FREQUENCY_SENSOR,
)

NEUTRAL_CURRENT_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _current_sensor(
        "current_neutral",
        enabled=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

THREE_PHASE_CORE_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _voltage_sensor("voltage_l1"),
    _voltage_sensor("voltage_l2"),
    _voltage_sensor("voltage_l3"),
    _current_sensor("current_l1"),
    _current_sensor("current_l2"),
    _current_sensor("current_l3"),
    _active_power_sensor("active_power_total", translation_key="active_power"),
    _active_power_sensor("active_power_l1"),
    _active_power_sensor("active_power_l2"),
    _active_power_sensor("active_power_l3"),
    _apparent_power_sensor("apparent_power_total", translation_key="apparent_power"),
    _apparent_power_sensor("apparent_power_l1"),
    _apparent_power_sensor("apparent_power_l2"),
    _apparent_power_sensor("apparent_power_l3"),
    _reactive_power_sensor("reactive_power_total", translation_key="reactive_power"),
    _reactive_power_sensor("reactive_power_l1"),
    _reactive_power_sensor("reactive_power_l2"),
    _reactive_power_sensor("reactive_power_l3"),
    _power_factor_sensor("power_factor_total", translation_key="power_factor"),
    _power_factor_sensor("power_factor_l1"),
    _power_factor_sensor("power_factor_l2"),
    _power_factor_sensor("power_factor_l3"),
    FREQUENCY_SENSOR,
    _phase_angle_sensor("phase_angle_l1_l2"),
    _phase_angle_sensor("phase_angle_l1_l3"),
    _phase_angle_sensor("phase_angle_l2_l3"),
)

THREE_PHASE_SMART_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _voltage_sensor("line_voltage_l1_l2", enabled=False),
    _voltage_sensor("line_voltage_l2_l3", enabled=False),
    _voltage_sensor("line_voltage_l1_l3", enabled=False),
    _thd_sensor("voltage_thd_l1"),
    _thd_sensor("voltage_thd_l2"),
    _thd_sensor("voltage_thd_l3"),
    _energy_sensor("energy_l1", enabled=False),
    _energy_sensor("energy_l2", enabled=False),
    _energy_sensor("energy_l3", enabled=False),
)

COMMON_ACTIVE_ENERGY_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _energy_sensor("energy_total", offset_source="total"),
    _energy_sensor("energy_tariff_1", tariff=1, offset_source="tariff"),
    _energy_sensor("energy_tariff_2", tariff=2, offset_source="tariff"),
    _energy_sensor("energy_tariff_3", tariff=3, offset_source="tariff"),
    _energy_sensor("energy_tariff_4", tariff=4, offset_source="tariff"),
)

REACTIVE_ENERGY_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _reactive_energy_sensor("reactive_energy_total"),
    _reactive_energy_sensor("reactive_energy_tariff_1", tariff=1),
    _reactive_energy_sensor("reactive_energy_tariff_2", tariff=2),
    _reactive_energy_sensor("reactive_energy_tariff_3", tariff=3),
    _reactive_energy_sensor("reactive_energy_tariff_4", tariff=4),
)

PERIOD_AND_REVERSE_ENERGY_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _energy_sensor("energy_today"),
    _energy_sensor("energy_yesterday", enabled=False, state_class=None),
    _energy_sensor("energy_total_reverse", enabled=False),
    _reactive_energy_sensor("reactive_energy_total_reverse"),
)

BATTERY_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _voltage_sensor(
        "battery_voltage",
        enabled=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

OPERATING_TIME_SENSORS: tuple[MercurySensorEntityDescription, ...] = (
    _duration_hours_sensor("operating_time"),
    _duration_hours_sensor("battery_operating_time"),
)


# ---------------------------------------------------------------------------
# Reusable capability sets
# ---------------------------------------------------------------------------

_UNIFIED_COMMON_CAPS: frozenset[Capability] = frozenset(
    {
        Capability.REACTIVE_POWER,
        Capability.APPARENT_POWER,
        Capability.POWER_FACTOR,
        Capability.FREQUENCY,
        Capability.PERIOD_ENERGY,
        Capability.REVERSE_ENERGY,
        Capability.REACTIVE_ENERGY,
        Capability.ACTIVE_TARIFF,
    }
)

_THREE_PHASE_CORE_CAPS: frozenset[Capability] = _UNIFIED_COMMON_CAPS | {
    Capability.PHASE_ANGLES
}

_THREE_PHASE_SMART_CAPS: frozenset[Capability] = _THREE_PHASE_CORE_CAPS | {
    Capability.LINE_VOLTAGE,
    Capability.VOLTAGE_THD,
    Capability.PER_PHASE_ENERGY,
    Capability.TEMPERATURE,
}


# ---------------------------------------------------------------------------
# Meter specification & registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class MeterSpec:
    """Declarative specification for a supported Mercury electricity meter."""

    model: MeterModel
    model_name: str
    protocol: ProtocolFamily
    phases: Literal[1, 3]
    capabilities: frozenset[Capability]
    sensors: tuple[MercurySensorEntityDescription, ...]
    default_password_encoding: PasswordEncoding = PASSWORD_ENCODING_HEX

    @property
    def requires_auth(self) -> bool:
        """Return True if this meter requires Level 1 channel authentication."""
        return self.protocol == ProtocolFamily.V2

    @property
    def min_address(self) -> int:
        """Return minimum valid RS-485 address for this meter."""
        return V2_MIN_ADDRESS if self.protocol == ProtocolFamily.V2 else V1_MIN_ADDRESS

    @property
    def max_address(self) -> int:
        """Return maximum valid RS-485 address for this meter."""
        return V2_MAX_ADDRESS if self.protocol == ProtocolFamily.V2 else V1_MAX_ADDRESS

    @property
    def broadcast_address(self) -> int | None:
        """Return single-meter broadcast address if supported, else None."""
        return V2_DEFAULT_ADDRESS if self.protocol == ProtocolFamily.V2 else None

    @property
    def first_unicast_address(self) -> int | None:
        """Return suggested unicast address for multi-meter buses, else None."""
        return 1 if self.protocol == ProtocolFamily.V2 else None


_FULL_ENERGY_SENSORS = (
    COMMON_ACTIVE_ENERGY_SENSORS
    + PERIOD_AND_REVERSE_ENERGY_SENSORS
    + REACTIVE_ENERGY_SENSORS
)

_SINGLE_PHASE_FULL_SENSORS = (
    SINGLE_PHASE_CORE_SENSORS
    + SINGLE_PHASE_EXTENDED_SENSORS
    + _FULL_ENERGY_SENSORS
    + ACTIVE_TARIFF_SENSORS
)

_SINGLE_PHASE_SMART_SENSORS = (
    SINGLE_PHASE_CORE_SENSORS
    + SINGLE_PHASE_EXTENDED_SENSORS
    + NEUTRAL_CURRENT_SENSORS
    + _FULL_ENERGY_SENSORS
    + TEMPERATURE_SENSORS
    + ACTIVE_TARIFF_SENSORS
)

_THREE_PHASE_BASE_SENSORS = (
    THREE_PHASE_CORE_SENSORS + _FULL_ENERGY_SENSORS + ACTIVE_TARIFF_SENSORS
)

_THREE_PHASE_SMART_SENSORS = (
    THREE_PHASE_CORE_SENSORS
    + THREE_PHASE_SMART_SENSORS
    + _FULL_ENERGY_SENSORS
    + TEMPERATURE_SENSORS
    + ACTIVE_TARIFF_SENSORS
)


METER_REGISTRY: dict[MeterModel, MeterSpec] = {
    # Single-phase stateless models (Mercury 200 / 206)
    MeterModel.MERCURY_200: MeterSpec(
        model=MeterModel.MERCURY_200,
        model_name="Mercury 200",
        protocol=ProtocolFamily.V1,
        phases=1,
        capabilities=frozenset({Capability.BATTERY_VOLTAGE, Capability.ACTIVE_TARIFF}),
        sensors=(
            SINGLE_PHASE_CORE_SENSORS
            + COMMON_ACTIVE_ENERGY_SENSORS
            + BATTERY_SENSORS
            + ACTIVE_TARIFF_SENSORS
        ),
    ),
    MeterModel.MERCURY_206: MeterSpec(
        model=MeterModel.MERCURY_206,
        model_name="Mercury 206",
        protocol=ProtocolFamily.V1,
        phases=1,
        capabilities=frozenset(
            {
                Capability.REACTIVE_POWER,
                Capability.APPARENT_POWER,
                Capability.POWER_FACTOR,
                Capability.FREQUENCY,
                Capability.REACTIVE_ENERGY,
                Capability.BATTERY_VOLTAGE,
                Capability.ACTIVE_TARIFF,
                Capability.OPERATING_TIME,
            }
        ),
        sensors=(
            SINGLE_PHASE_CORE_SENSORS
            + SINGLE_PHASE_EXTENDED_SENSORS
            + COMMON_ACTIVE_ENERGY_SENSORS
            + REACTIVE_ENERGY_SENSORS
            + BATTERY_SENSORS
            + ACTIVE_TARIFF_SENSORS
            + OPERATING_TIME_SENSORS
        ),
    ),
    # Single-phase authenticated models
    MeterModel.MERCURY_150: MeterSpec(
        model=MeterModel.MERCURY_150,
        model_name="Mercury 150",
        protocol=ProtocolFamily.V2,
        phases=1,
        capabilities=_UNIFIED_COMMON_CAPS | {Capability.TEMPERATURE},
        sensors=_SINGLE_PHASE_FULL_SENSORS + TEMPERATURE_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
    MeterModel.MERCURY_203_2TD: MeterSpec(
        model=MeterModel.MERCURY_203_2TD,
        model_name="Mercury 203.2TD",
        protocol=ProtocolFamily.V2,
        phases=1,
        capabilities=_UNIFIED_COMMON_CAPS,
        sensors=_SINGLE_PHASE_FULL_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
    MeterModel.MERCURY_204: MeterSpec(
        model=MeterModel.MERCURY_204,
        model_name="Mercury 204",
        protocol=ProtocolFamily.V2,
        phases=1,
        capabilities=_UNIFIED_COMMON_CAPS
        | {Capability.NEUTRAL_CURRENT, Capability.TEMPERATURE},
        sensors=_SINGLE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
    MeterModel.MERCURY_208: MeterSpec(
        model=MeterModel.MERCURY_208,
        model_name="Mercury 208",
        protocol=ProtocolFamily.V2,
        phases=1,
        capabilities=_UNIFIED_COMMON_CAPS
        | {Capability.NEUTRAL_CURRENT, Capability.TEMPERATURE},
        sensors=_SINGLE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
    # Three-phase authenticated models
    MeterModel.MERCURY_230: MeterSpec(
        model=MeterModel.MERCURY_230,
        model_name="Mercury 230",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_CORE_CAPS,
        sensors=_THREE_PHASE_BASE_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_HEX,
    ),
    MeterModel.MERCURY_231: MeterSpec(
        model=MeterModel.MERCURY_231,
        model_name="Mercury 231",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_CORE_CAPS,
        sensors=_THREE_PHASE_BASE_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_HEX,
    ),
    MeterModel.MERCURY_234: MeterSpec(
        model=MeterModel.MERCURY_234,
        model_name="Mercury 234",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_SMART_CAPS,
        sensors=_THREE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_HEX,
    ),
    MeterModel.MERCURY_236: MeterSpec(
        model=MeterModel.MERCURY_236,
        model_name="Mercury 236",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_SMART_CAPS,
        sensors=_THREE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_HEX,
    ),
    MeterModel.MERCURY_238: MeterSpec(
        model=MeterModel.MERCURY_238,
        model_name="Mercury 238",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_SMART_CAPS,
        sensors=_THREE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
    MeterModel.MERCURY_350: MeterSpec(
        model=MeterModel.MERCURY_350,
        model_name="Mercury 350",
        protocol=ProtocolFamily.V2,
        phases=3,
        capabilities=_THREE_PHASE_SMART_CAPS,
        sensors=_THREE_PHASE_SMART_SENSORS,
        default_password_encoding=PASSWORD_ENCODING_ASCII,
    ),
}


def get_meter_spec(model: MeterModel | str) -> MeterSpec:
    """Resolve a ``MeterSpec`` from a ``MeterModel`` enum or string value."""
    return METER_REGISTRY[MeterModel(model)]
