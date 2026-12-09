"""Sensors: dose rate, dose, pulse counts and the measurement state.

The dose of the current day, month and year is kept here too: the device
only counts one running total.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DOSE_RATE_UNIT,
    DEFAULT_DOSE_RATE_UNIT,
    STATE_ALARM_1,
    STATE_ALARM_2,
    STATE_MEASURING,
    STATE_OFF,
    STATE_NORMAL,
    UNIT_COUNTS_PER_MINUTE,
    UNIT_MICROSIEVERT,
    UNIT_MILLISIEVERT,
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


# Enough for one device dose step (0.01 µSv) expressed in mSv.
_PERIOD_DOSE_DECIMALS = 6

# After a restart the device does not report its saved running dose at once:
# it starts a few tenths of a microsievert lower and climbs back in steps of
# 0.01 µSv every few seconds. Such a dip is not new dose. Only a running dose
# that fell below this fraction of what was already counted is taken for a
# counter cleared on the device.
_CLEARED_DOSE_FRACTION = 0.5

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
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.measurement.total_pulses if data.measurement else None,
    ),
    RadiaScanSensorDescription(
        key="state",
        translation_key="state",
        device_class=SensorDeviceClass.ENUM,
        options=[STATE_OFF, *_STATE_BY_RESULT_STATE.values()],
        value_fn=lambda data: (
            _STATE_BY_RESULT_STATE.get(data.status.result_state)
            if data.status.powered
            else STATE_OFF
        ),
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
        value_fn=lambda data: data.event_log_usage_percent,
    ),
)

_MICROSIEVERT_PER_MILLISIEVERT = 1000


@dataclass(frozen=True, kw_only=True)
class RadiaScanPeriodDoseDescription(SensorEntityDescription):
    """Describes a dose sensor that starts from zero every calendar period."""

    # Start of the period that the given local time falls into.
    period_start_fn: Callable[[datetime], datetime]
    microsievert_per_unit: float = 1


def _start_of_day(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


PERIOD_DOSE_SENSORS: tuple[RadiaScanPeriodDoseDescription, ...] = (
    RadiaScanPeriodDoseDescription(
        key="dose_today",
        translation_key="dose_today",
        native_unit_of_measurement=UNIT_MICROSIEVERT,
        suggested_display_precision=2,
        period_start_fn=_start_of_day,
    ),
    RadiaScanPeriodDoseDescription(
        key="dose_this_month",
        translation_key="dose_this_month",
        native_unit_of_measurement=UNIT_MICROSIEVERT,
        suggested_display_precision=1,
        period_start_fn=lambda now: _start_of_day(now).replace(day=1),
    ),
    RadiaScanPeriodDoseDescription(
        key="dose_this_year",
        translation_key="dose_this_year",
        native_unit_of_measurement=UNIT_MILLISIEVERT,
        suggested_display_precision=3,
        microsievert_per_unit=_MICROSIEVERT_PER_MILLISIEVERT,
        period_start_fn=lambda now: _start_of_day(now).replace(month=1, day=1),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(RadiaScanSensor(coordinator, description) for description in SENSORS),
            *(
                RadiaScanPeriodDoseSensor(coordinator, description)
                for description in PERIOD_DOSE_SENSORS
            ),
        ]
    )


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


@dataclass
class _PeriodDose(ExtraStoredData):
    """What a period dose sensor has to remember across restarts."""

    period_start: datetime
    microsievert: float
    # The device's running dose when it was last added to this period.
    device_microsievert: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "period_start": self.period_start.isoformat(),
            "microsievert": self.microsievert,
            "device_microsievert": self.device_microsievert,
        }

    @classmethod
    def from_dict(cls, stored: dict[str, Any]) -> Self | None:
        period_start = dt_util.parse_datetime(stored.get("period_start", ""))
        if period_start is None:
            return None
        return cls(period_start, stored["microsievert"], stored["device_microsievert"])


class RadiaScanPeriodDoseSensor(RadiaScanEntity, RestoreEntity, SensorEntity):
    """Dose accumulated since the start of the current day, month or year.

    The device keeps one running dose. This sensor adds up its increments and
    starts again from zero when a new period begins. The running dose keeps
    counting while Home Assistant is down, so that dose is not lost: it is
    added once Home Assistant is back.
    """

    entity_description: RadiaScanPeriodDoseDescription
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self, coordinator: RadiaScanCoordinator, description: RadiaScanPeriodDoseDescription
    ) -> None:
        super().__init__(coordinator, description)
        self._dose = _PeriodDose(self._current_period_start(), 0.0, None)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (stored := await self.async_get_last_extra_data()) is not None:
            self._dose = _PeriodDose.from_dict(stored.as_dict()) or self._dose
        self._add_new_dose()

    @property
    def extra_restore_state_data(self) -> _PeriodDose:
        return self._dose

    @property
    def native_value(self) -> float:
        # Rounded to hide the noise that adding up floats leaves behind
        # (0.0399999999999998 instead of 0.04).
        value = self._dose.microsievert / self.entity_description.microsievert_per_unit
        return round(value, _PERIOD_DOSE_DECIMALS)

    @property
    def last_reset(self) -> datetime:
        return self._dose.period_start

    @callback
    def _handle_coordinator_update(self) -> None:
        self._add_new_dose()
        super()._handle_coordinator_update()

    def _current_period_start(self) -> datetime:
        return self.entity_description.period_start_fn(dt_util.now())

    def _add_new_dose(self) -> None:
        dose = self._dose
        if (period_start := self._current_period_start()) != dose.period_start:
            dose.period_start = period_start
            dose.microsievert = 0.0

        measurement = self.data.measurement
        if measurement is None:
            return
        device_microsievert = measurement.dose_microsievert
        counted_up_to = dose.device_microsievert
        if counted_up_to is None or device_microsievert < counted_up_to * _CLEARED_DOSE_FRACTION:
            # The first reading, or the running dose was cleared on the
            # device: nothing to add, only a new point to count from.
            dose.device_microsievert = device_microsievert
        elif device_microsievert > counted_up_to:
            dose.microsievert += device_microsievert - counted_up_to
            dose.device_microsievert = device_microsievert
        # Otherwise the device is catching up after a restart, see
        # _CLEARED_DOSE_FRACTION: that dose is already counted.
