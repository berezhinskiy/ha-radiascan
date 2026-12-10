"""Buttons: restart the measurement, set the device clock, erase the log."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import RadiaScanConfigEntry
from .device import RadiaScanClient
from .entity import RadiaScanEntity


@dataclass(frozen=True, kw_only=True)
class RadiaScanButtonDescription(ButtonEntityDescription):
    """Describes a button and the device command it sends."""

    press_fn: Callable[[RadiaScanClient], None]


BUTTONS: tuple[RadiaScanButtonDescription, ...] = (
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

# Version 0.2.6 had a "Switch on" button.
_RETIRED_BUTTON_KEYS = ("power_on",)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    _remove_retired_buttons(hass, coordinator.device_info.hardware_id)
    async_add_entities(RadiaScanButton(coordinator, description) for description in BUTTONS)


def _remove_retired_buttons(hass: HomeAssistant, hardware_id: str) -> None:
    """Forget the buttons that an earlier version had and this one has not."""
    registry = er.async_get(hass)
    for key in _RETIRED_BUTTON_KEYS:
        if entity_id := registry.async_get_entity_id("button", DOMAIN, f"{hardware_id}_{key}"):
            registry.async_remove(entity_id)


class RadiaScanButton(RadiaScanEntity, ButtonEntity):
    """A one-shot command for the dosimeter."""

    entity_description: RadiaScanButtonDescription

    async def async_press(self) -> None:
        await self.coordinator.async_command(self.entity_description.press_fn)
