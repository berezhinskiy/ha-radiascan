"""Switches: screen, sound and on/off device settings."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RadiaScanConfigEntry, RadiaScanCoordinator, RadiaScanData
from .entity import RadiaScanEntity


@dataclass(frozen=True, kw_only=True)
class RadiaScanSwitchDescription(SwitchEntityDescription):
    """Describes a switch: how to read it and how to set it."""

    is_on_fn: Callable[[RadiaScanData], bool]
    set_fn: Callable[[RadiaScanCoordinator, bool], Awaitable[None]]


def _setting_switch(key: str, *, enabled_by_default: bool) -> RadiaScanSwitchDescription:
    """A switch backed by a one-bit field of the device settings block."""
    return RadiaScanSwitchDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=enabled_by_default,
        is_on_fn=lambda data: bool(getattr(data.settings, key)),
        set_fn=lambda coordinator, on: coordinator.async_change_settings(**{key: int(on)}),
    )


SWITCHES: tuple[RadiaScanSwitchDescription, ...] = (
    RadiaScanSwitchDescription(
        key="screen",
        translation_key="screen",
        is_on_fn=lambda data: data.status.screen_on,
        set_fn=lambda coordinator, on: coordinator.async_command(
            lambda client: client.set_screen(on)
        ),
    ),
    RadiaScanSwitchDescription(
        key="sound",
        translation_key="sound",
        # The master switch: off silences pulse, button and alarm sounds alike.
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda data: data.status.sound_on,
        set_fn=lambda coordinator, on: coordinator.async_command(
            lambda client: client.set_sound(on)
        ),
    ),
    _setting_switch("click_sound_on", enabled_by_default=True),
    _setting_switch("button_sound_on", enabled_by_default=True),
    _setting_switch("leds_on", enabled_by_default=True),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(RadiaScanSwitch(coordinator, description) for description in SWITCHES)


class RadiaScanSwitch(RadiaScanEntity, SwitchEntity):
    """Something on the dosimeter that can be turned on and off."""

    entity_description: RadiaScanSwitchDescription

    @property
    def is_on(self) -> bool:
        return self.entity_description.is_on_fn(self.data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.entity_description.set_fn(self.coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.entity_description.set_fn(self.coordinator, False)
