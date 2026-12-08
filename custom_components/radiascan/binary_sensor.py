"""Binary sensors: measurement progress and the two alarm levels."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RadiaScanConfigEntry, RadiaScanData
from .device import ResultState
from .entity import RadiaScanEntity


@dataclass(frozen=True, kw_only=True)
class RadiaScanBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor and how to read it from the data."""

    is_on_fn: Callable[[RadiaScanData], bool]


BINARY_SENSORS: tuple[RadiaScanBinarySensorDescription, ...] = (
    RadiaScanBinarySensorDescription(
        key="measuring",
        translation_key="measuring",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda data: data.status.measuring,
    ),
    # The device compares its dose rate with its own two thresholds and
    # drives its LED and sound from the outcome; these mirror that outcome.
    # Level 1 stays on while level 2 is active: both thresholds are exceeded.
    RadiaScanBinarySensorDescription(
        key="alarm_level_1",
        translation_key="alarm_level_1",
        device_class=BinarySensorDeviceClass.SAFETY,
        is_on_fn=lambda data: (
            data.status.result_state in (ResultState.ALARM_1, ResultState.ALARM_2)
        ),
    ),
    RadiaScanBinarySensorDescription(
        key="alarm_level_2",
        translation_key="alarm_level_2",
        device_class=BinarySensorDeviceClass.SAFETY,
        is_on_fn=lambda data: data.status.result_state is ResultState.ALARM_2,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        RadiaScanBinarySensor(coordinator, description) for description in BINARY_SENSORS
    )


class RadiaScanBinarySensor(RadiaScanEntity, BinarySensorEntity):
    """An on/off fact about the dosimeter."""

    entity_description: RadiaScanBinarySensorDescription

    @property
    def is_on(self) -> bool:
        return self.entity_description.is_on_fn(self.data)
