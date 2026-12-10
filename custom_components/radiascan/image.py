"""Image: what the device screen shows."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import RadiaScanConfigEntry, RadiaScanCoordinator
from .device import ScreenImage
from .entity import RadiaScanEntity

SCREEN = ImageEntityDescription(key="screen", translation_key="screen")

# The screen is 160 x 128 pixels. Drawn larger, it stays sharp when a
# dashboard stretches it.
_PNG_SCALE = 3


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RadiaScanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([RadiaScanScreen(hass, entry.runtime_data)])


class RadiaScanScreen(RadiaScanEntity, ImageEntity):
    """A copy of the device screen, renewed when a newly read picture differs.

    How often the screen is read is an option of the integration.

    The device keeps drawing while its screen is dark, so the copy stays
    current with the screen switched off.
    """

    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, coordinator: RadiaScanCoordinator) -> None:
        RadiaScanEntity.__init__(self, coordinator, SCREEN)
        ImageEntity.__init__(self, hass)
        self._screen: ScreenImage | None = None
        self._png: bytes | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.coordinator.screen_wanted = True

    async def async_will_remove_from_hass(self) -> None:
        self.coordinator.screen_wanted = False
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        screen = self.data.screen
        if screen is not None and screen != self._screen:
            self._screen = screen
            self._png = None
            self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        if self._screen is None:
            return None
        if self._png is None:
            self._png = await self.hass.async_add_executor_job(self._screen.to_png, _PNG_SCALE)
        return self._png
