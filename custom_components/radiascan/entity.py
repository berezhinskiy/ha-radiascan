"""Base class shared by all RadiaScan entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SERIAL_NUMBER, DOMAIN, MANUFACTURER, MODEL
from .coordinator import RadiaScanCoordinator, RadiaScanData


class RadiaScanEntity(CoordinatorEntity[RadiaScanCoordinator]):
    """An entity of the dosimeter device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: RadiaScanCoordinator, description: EntityDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        device = coordinator.device_info
        self._attr_unique_id = f"{device.hardware_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.hardware_id)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=MODEL,
            sw_version=device.firmware_version,
            serial_number=coordinator.config_entry.data.get(CONF_SERIAL_NUMBER),
        )

    @property
    def data(self) -> RadiaScanData:
        return self.coordinator.data
