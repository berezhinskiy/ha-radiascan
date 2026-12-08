"""Selects: measurement mode and enumerated device settings."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RadiaScanConfigEntry, RadiaScanCoordinator, RadiaScanData
from .device import GammaDisplay, Mode, Settings
from .entity import RadiaScanEntity


@dataclass(frozen=True, kw_only=True)
class RadiaScanSelectDescription(SelectEntityDescription):
    """Describes a select: how to read the current option and set a new one."""

    current_fn: Callable[[RadiaScanData], str | None]
    select_fn: Callable[[RadiaScanCoordinator, str], Awaitable[None]]


def _name(member: Mode | GammaDisplay) -> str:
    return member.name.lower()


def _setting_select(
    key: str, values: tuple, *, enabled_by_default: bool, stored_as_index: bool
) -> RadiaScanSelectDescription:
    """A select backed by an enumerated field of the device settings block.

    ``values`` lists the choices in device order. Some fields store the
    position in that list, others store the value itself.
    """
    options = [str(value) for value in values]

    def current(data: RadiaScanData) -> str | None:
        stored = getattr(data.settings, key)
        if not stored_as_index:
            return str(stored) if stored in values else None
        return options[stored] if stored < len(options) else None

    def select(coordinator: RadiaScanCoordinator, option: str) -> Awaitable[None]:
        index = options.index(option)
        stored = index if stored_as_index else values[index]
        return coordinator.async_change_settings(**{key: stored})

    return RadiaScanSelectDescription(
        key=key,
        translation_key=key,
        options=options,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=enabled_by_default,
        current_fn=current,
        select_fn=select,
    )


SELECTS: tuple[RadiaScanSelectDescription, ...] = (
    RadiaScanSelectDescription(
        key="mode",
        translation_key="mode",
        options=[_name(mode) for mode in Mode],
        current_fn=lambda data: _name(data.status.mode),
        select_fn=lambda coordinator, option: coordinator.async_command(
            lambda client: client.set_mode(Mode[option.upper()])
        ),
    ),
    RadiaScanSelectDescription(
        key="gamma_display",
        translation_key="gamma_display",
        options=[_name(display) for display in GammaDisplay],
        # The sub-mode means something else outside gamma mode.
        current_fn=lambda data: (
            _name(GammaDisplay(data.status.sub_mode))
            if data.status.mode is Mode.GAMMA and data.status.sub_mode in tuple(GammaDisplay)
            else None
        ),
        select_fn=lambda coordinator, option: coordinator.async_command(
            lambda client: client.set_gamma_display(GammaDisplay[option.upper()])
        ),
    ),
    _setting_select(
        "alarm_sound", Settings.ALARM_SOUND, enabled_by_default=True, stored_as_index=True
    ),
    _setting_select(
        "screen_sleep",
        Settings.SCREEN_SLEEP_SECONDS,
        enabled_by_default=True,
        stored_as_index=True,
    ),
    _setting_select(
        "led_brightness_percent",
        Settings.LED_BRIGHTNESS_PERCENT,
        enabled_by_default=False,
        stored_as_index=False,
    ),
    _setting_select(
        "screen_contrast_percent",
        Settings.SCREEN_CONTRAST_PERCENT,
        enabled_by_default=False,
        stored_as_index=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(RadiaScanSelect(coordinator, description) for description in SELECTS)


class RadiaScanSelect(RadiaScanEntity, SelectEntity):
    """A choice among several device states or setting values."""

    entity_description: RadiaScanSelectDescription

    @property
    def current_option(self) -> str | None:
        return self.entity_description.current_fn(self.data)

    async def async_select_option(self, option: str) -> None:
        await self.entity_description.select_fn(self.coordinator, option)
