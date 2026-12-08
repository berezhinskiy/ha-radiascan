"""Sensors: dose rate, dose, pulse counts and the measurement state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_DOSE_RATE_UNIT,
    DEFAULT_DOSE_RATE_UNIT,
    STATE_ALARM_1,
    STATE_ALARM_2,
    STATE_MEASURING,
    STATE_NORMAL,
    UNIT_COUNTS_PER_MINUTE,
    UNIT_MICROSIEVERT,
    UNIT_NANOSIEVERT_PER_HOUR,
    UNIT_PULSES,
)
from .coordinator import RadiaScanConfigEntry, RadiaScanCoordinator, RadiaScanData
from .device import ResultState
from .entity import RadiaScanEntity

# The "State" sensor mirrors what the device reports about its measurement.
_STATE_BY_RESULT_STATE = {
    ResultState.NO_DATA: STATE_MEASURING,
    ResultState.NORMAL: STATE_NORMAL,
    ResultState.ALARM_1: STATE_ALARM_1,
    ResultState.ALARM_2: STATE_ALARM_2,
}

_NANOSIEVERT_PER_MICROSIEVERT = 1000


@dataclass(frozen=True, kw_only=True)
class RadiaScanSensorDescription(SensorEntityDescription):
    """Describes a sensor and how to read its value from the data."""

    value_fn: Callable[[RadiaScanData], float | int | str | None]
    # Dose rate sensors follow the unit chosen in the integration options.
    is_dose_rate: bool = False


SENSORS: tuple[RadiaScanSensorDescription, ...] = (
    RadiaScanSensorDescription(
        key="dose_rate",
        translation_key="dose_rate",
        state_class=SensorStateClass.MEASUREMENT,
        is_dose_rate=True,
        value_fn=lambda data: (
            data.measurement.dose_rate_microsievert_per_hour if data.measurement else None
        ),
    ),
    RadiaScanSensorDescription(
        key="dose_rate_fast",
        translation_key="dose_rate_fast",
        state_class=SensorStateClass.MEASUREMENT,
        is_dose_rate=True,
        value_fn=lambda data: data.fast_dose_rate,
    ),
    RadiaScanSensorDescription(
        key="dose_rate_error",
        translation_key="dose_rate_error",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda data: (
            data.measurement.dose_rate_error_percent if data.measurement else None
        ),
    ),
    RadiaScanSensorDescription(
        key="dose",
        translation_key="dose",
        native_unit_of_measurement=UNIT_MICROSIEVERT,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_fn=lambda data: data.measurement.dose_microsievert if data.measurement else None,
    ),
    RadiaScanSensorDescription(
        key="total_pulses",
        translation_key="total_pulses",
        native_unit_of_measurement=UNIT_PULSES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.measurement.total_pulses if data.measurement else None,
    ),
    RadiaScanSensorDescription(
        key="state",
        translation_key="state",
        device_class=SensorDeviceClass.ENUM,
        options=list(_STATE_BY_RESULT_STATE.values()),
        value_fn=lambda data: _STATE_BY_RESULT_STATE.get(data.status.result_state),
    ),
    RadiaScanSensorDescription(
        key="count_rate",
        translation_key="count_rate",
        native_unit_of_measurement=UNIT_COUNTS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.counts_per_minute,
    ),
    RadiaScanSensorDescription(
        key="dose_error",
        translation_key="dose_error",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.measurement.dose_error_percent if data.measurement else None,
    ),
    RadiaScanSensorDescription(
        key="measurement_duration",
        translation_key="measurement_duration",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.measurement.seconds if data.measurement else None,
    ),
    RadiaScanSensorDescription(
        key="event_log_usage",
        translation_key="event_log_usage",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.event_log_usage_percent,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(RadiaScanSensor(coordinator, description) for description in SENSORS)


class RadiaScanSensor(RadiaScanEntity, SensorEntity):
    """A value read from the dosimeter."""

    entity_description: RadiaScanSensorDescription

    def __init__(
        self, coordinator: RadiaScanCoordinator, description: RadiaScanSensorDescription
    ) -> None:
        super().__init__(coordinator, description)
        if description.is_dose_rate:
            unit = coordinator.config_entry.options.get(CONF_DOSE_RATE_UNIT, DEFAULT_DOSE_RATE_UNIT)
            self._in_nanosievert = unit == UNIT_NANOSIEVERT_PER_HOUR
            self._attr_native_unit_of_measurement = unit
            self._attr_suggested_display_precision = 0 if self._in_nanosievert else 3

    @property
    def native_value(self) -> float | int | str | None:
        value = self.entity_description.value_fn(self.data)
        if value is None or not self.entity_description.is_dose_rate:
            return value
        if self._in_nanosievert:
            return value * _NANOSIEVERT_PER_MICROSIEVERT
        return value
