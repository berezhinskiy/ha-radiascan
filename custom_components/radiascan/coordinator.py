"""Polls the dosimeter and keeps the latest data for all entities."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SCREEN_REFRESH_SECONDS,
    CONF_SYNC_TIME,
    DEFAULT_SCREEN_REFRESH_SECONDS,
    DEFAULT_SYNC_TIME,
    DOMAIN,
    FAST_DOSE_RATE_WINDOW_SECONDS,
    UPDATE_INTERVAL,
)
from .device import (
    DeviceInfo,
    Measurement,
    Mode,
    PulseRateWindow,
    RadiaScanClient,
    RadiaScanError,
    ScreenImage,
    Settings,
    Status,
)

_LOGGER = logging.getLogger(__name__)

# A device with a result ready sends a frame every recording interval, until
# its event log is full: frames are the records of that log, and a device set
# to erase the log by hand stops writing them. It keeps counting and
# answering all the while. After this long without a frame the last one is no
# longer shown as current.
_MIN_FRAME_TIMEOUT_SECONDS = 60.0
_FRAME_TIMEOUT_INTERVALS = 3

type RadiaScanConfigEntry = ConfigEntry[RadiaScanCoordinator]


@dataclass(frozen=True)
class RadiaScanData:
    """A snapshot of everything the entities show."""

    status: Status
    settings: Settings
    measurement: Measurement | None
    fast_dose_rate: float | None
    counts_per_minute: float | None
    event_log_usage_percent: float
    screen: ScreenImage | None


class RadiaScanCoordinator(DataUpdateCoordinator[RadiaScanData]):
    """Owns the USB connection and refreshes the data every few seconds."""

    config_entry: RadiaScanConfigEntry
    device_info: DeviceInfo

    def __init__(self, hass: HomeAssistant, entry: RadiaScanConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL
        )
        self._client: RadiaScanClient | None = None
        # The client is blocking and not thread-safe: one request at a time.
        self._usb_lock = asyncio.Lock()
        self._pulse_rate = PulseRateWindow(FAST_DOSE_RATE_WINDOW_SECONDS)
        self._last_measurement: Measurement | None = None
        # When the last frame arrived, or since when one is awaited.
        self._frame_awaited_since: float | None = None
        self._frames_stalled = False
        # Set by the screen image entity: the picture takes several requests,
        # so it is read only while somebody shows it.
        self.screen_wanted = False
        self._screen_refresh_seconds: float = entry.options.get(
            CONF_SCREEN_REFRESH_SECONDS, DEFAULT_SCREEN_REFRESH_SECONDS
        )
        self._screen: ScreenImage | None = None
        self._screen_read_at: float | None = None

    # --- connection --------------------------------------------------------

    def _connect(self) -> None:
        """Open the device and read its identity. Runs in a worker thread."""
        client = RadiaScanClient.open()
        try:
            self.device_info = client.read_device_info()
            if self.config_entry.options.get(CONF_SYNC_TIME, DEFAULT_SYNC_TIME):
                client.set_time(dt_util.now())
        except RadiaScanError:
            client.close()
            raise
        self._client = client
        self._frame_awaited_since = None  # a new connection waits afresh
        self._screen_read_at = None

    def _disconnect(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        async with self._usb_lock:
            await self.hass.async_add_executor_job(self._disconnect)

    # --- polling -----------------------------------------------------------

    async def _async_update_data(self) -> RadiaScanData:
        async with self._usb_lock:
            try:
                return await self.hass.async_add_executor_job(self._poll)
            except RadiaScanError as err:
                # Drop the connection so the next poll starts from scratch;
                # this is what recovers from the cable being re-plugged.
                await self.hass.async_add_executor_job(self._disconnect)
                self._forget_measurements()
                raise UpdateFailed(str(err)) from err

    def _poll(self) -> RadiaScanData:
        """Read the device once. Runs in a worker thread."""
        if self._client is None:
            self._connect()
        client = self._client
        assert client is not None

        status = client.read_status()
        settings = client.read_settings()
        measurements = client.read_measurements()
        for measurement in measurements:
            self._pulse_rate.add(measurement)
            self._last_measurement = measurement

        # Frames exist only for a gamma measurement that has produced a
        # result. Anything else makes the last frame stale.
        if status.mode is not Mode.GAMMA or not status.result_ready:
            self._forget_measurements()
            self._frame_awaited_since = None
        else:
            self._watch_for_stalled_frames(bool(measurements), settings)

        return RadiaScanData(
            status=status,
            settings=settings,
            measurement=self._last_measurement,
            fast_dose_rate=self._pulse_rate.dose_rate_microsievert_per_hour,
            counts_per_minute=self._pulse_rate.counts_per_minute,
            event_log_usage_percent=client.read_event_log_usage_percent(),
            screen=self._read_screen_when_due(client),
        )

    def _read_screen_when_due(self, client: RadiaScanClient) -> ScreenImage | None:
        """Return the screen picture, read anew once it is old enough."""
        if not self.screen_wanted:
            return None
        now = time.monotonic()
        # Polls are not exactly a second apart, so a reading that is due
        # within half a poll is taken now instead of a whole poll late.
        due_after = self._screen_refresh_seconds - UPDATE_INTERVAL.total_seconds() / 2
        if self._screen_read_at is None or now - self._screen_read_at >= due_after:
            self._screen = client.read_screen()
            self._screen_read_at = now
        return self._screen

    def _watch_for_stalled_frames(self, got_frames: bool, settings: Settings) -> None:
        """Stop showing the last frame when the device sends no new ones."""
        now = time.monotonic()
        if got_frames or self._frame_awaited_since is None:
            if got_frames and self._frames_stalled:
                _LOGGER.info("The device sends measurements again")
                self._frames_stalled = False
            self._frame_awaited_since = now
            return

        timeout = max(
            _MIN_FRAME_TIMEOUT_SECONDS,
            _FRAME_TIMEOUT_INTERVALS * settings.gamma_recording_interval_seconds,
        )
        if now - self._frame_awaited_since <= timeout:
            return
        self._forget_measurements()
        if not self._frames_stalled:
            _LOGGER.warning(
                "The device has a result ready but sent no measurement for %d seconds."
                " Its event log is probably full: erase it, and set the log to be"
                " erased automatically in the device menu",
                timeout,
            )
            self._frames_stalled = True

    def _forget_measurements(self) -> None:
        self._pulse_rate.clear()
        self._last_measurement = None

    # --- commands ----------------------------------------------------------

    async def async_command(self, command: Callable[[RadiaScanClient], Any]) -> None:
        """Run ``command`` against the device, then refresh the data."""
        async with self._usb_lock:
            if self._client is None:
                raise HomeAssistantError("The dosimeter is not connected")
            try:
                await self.hass.async_add_executor_job(command, self._client)
            except RadiaScanError as err:
                raise HomeAssistantError(f"The dosimeter rejected the command: {err}") from err
        await self.async_request_refresh()

    async def async_change_settings(self, **changes: int) -> None:
        """Change device settings, keeping every other setting as it is."""

        def read_modify_write(client: RadiaScanClient) -> None:
            settings = client.read_settings()
            for name, value in changes.items():
                setattr(settings, name, value)
            client.write_settings(settings)

        await self.async_command(read_modify_write)
