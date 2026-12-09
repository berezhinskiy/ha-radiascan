"""Buttons: switch the device on, restart the measurement, set the clock, erase the log."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import RadiaScanConfigEntry
from .device import RadiaScanClient
from .entity import RadiaScanEntity


@dataclass(frozen=True, kw_only=True)
class RadiaScanButtonDescription(ButtonEntityDescription):
    """Describes a button and the device command it sends."""

    press_fn: Callable[[RadiaScanClient], None]


BUTTONS: tuple[RadiaScanButtonDescription, ...] = (
    RadiaScanButtonDescription(
        key="power_on",
        translation_key="power_on",
        press_fn=lambda client: client.power_on(),
    ),
    RadiaScanButtonDescription(
        key="restart_measurement",
        translation_key="restart_measurement",
        press_fn=lambda client: client.restart_measurement(),
    ),
    RadiaScanButtonDescription(
        key="sync_time",
        translation_key="sync_time",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.set_time(dt_util.now()),
    ),
    RadiaScanButtonDescription(
        key="erase_event_log",
        translation_key="erase_event_log",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.erase_event_log(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(RadiaScanButton(coordinator, description) for description in BUTTONS)


class RadiaScanButton(RadiaScanEntity, ButtonEntity):
    """A one-shot command for the dosimeter."""

    entity_description: RadiaScanButtonDescription

    async def async_press(self) -> None:
        await self.coordinator.async_command(self.entity_description.press_fn)
