"""Numbers: alarm thresholds and the measurement recording interval."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import UNIT_MICROSIEVERT_PER_HOUR
from .coordinator import RadiaScanConfigEntry
from .device.const import MICROROENTGEN_PER_MICROSIEVERT
from .entity import RadiaScanEntity

ALARM_1_SETTING = "alarm_1_microroentgen_per_hour"
ALARM_2_SETTING = "alarm_2_microroentgen_per_hour"
RECORDING_INTERVAL_SETTING = "gamma_recording_interval_seconds"

ALARM_THRESHOLDS: tuple[NumberEntityDescription, ...] = tuple(
    NumberEntityDescription(
        key=setting,
        translation_key=setting,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UNIT_MICROSIEVERT_PER_HOUR,
        # The device stores thresholds in whole µR/h and accepts 10 µR/h and up.
        native_min_value=0.10,
        native_max_value=10000.0,
        native_step=0.01,
        mode=NumberMode.BOX,
    )
    for setting in (ALARM_1_SETTING, ALARM_2_SETTING)
)

RECORDING_INTERVAL = NumberEntityDescription(
    key=RECORDING_INTERVAL_SETTING,
    translation_key=RECORDING_INTERVAL_SETTING,
    entity_category=EntityCategory.CONFIG,
    entity_registry_enabled_default=False,
    native_unit_of_measurement=UnitOfTime.SECONDS,
    native_min_value=1,
    native_max_value=3600,
    native_step=1,
    mode=NumberMode.BOX,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                RadiaScanAlarmThreshold(coordinator, description)
                for description in ALARM_THRESHOLDS
            ),
            RadiaScanRecordingInterval(coordinator, RECORDING_INTERVAL),
        ]
    )


class RadiaScanAlarmThreshold(RadiaScanEntity, NumberEntity):
    """A dose rate alarm threshold, shown in µSv/h."""

    @property
    def native_value(self) -> float:
        stored = getattr(self.data.settings, self.entity_description.key)
        return stored / MICROROENTGEN_PER_MICROSIEVERT

    async def async_set_native_value(self, value: float) -> None:
        thresholds = {
            ALARM_1_SETTING: self.data.settings.alarm_1_microroentgen_per_hour,
            ALARM_2_SETTING: self.data.settings.alarm_2_microroentgen_per_hour,
        }
        thresholds[self.entity_description.key] = round(value * MICROROENTGEN_PER_MICROSIEVERT)
        if thresholds[ALARM_1_SETTING] > thresholds[ALARM_2_SETTING]:
            raise ServiceValidationError(
                "Alarm threshold 1 must not be higher than alarm threshold 2"
            )
        await self.coordinator.async_change_settings(
            **{self.entity_description.key: thresholds[self.entity_description.key]}
        )


class RadiaScanRecordingInterval(RadiaScanEntity, NumberEntity):
    """How often the device emits a measurement frame in gamma mode."""

    @property
    def native_value(self) -> int:
        return self.data.settings.gamma_recording_interval_seconds

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_change_settings(**{RECORDING_INTERVAL_SETTING: int(value)})
