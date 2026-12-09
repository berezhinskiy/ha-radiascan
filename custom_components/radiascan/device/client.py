"""Blocking USB client for the RadiaScan-701A dosimeter."""

from __future__ import annotations

import datetime as dt
import struct
import time

import usb.core
import usb.util

from .const import (
    ENDPOINT_IN,
    ENDPOINT_OUT,
    HELLO_PAYLOAD,
    KEY_NONE,
    KEY_POWER,
    MEASUREMENT_FRAME_SIZE,
    REPLY_OK,
    SEQUENCE_COUNT,
    SEQUENCE_FIRST,
    SETTINGS_SIZE,
    USB_PRODUCT_ID,
    USB_VENDOR_ID,
    Command,
    GammaDisplay,
    Mode,
    Register,
)
from .models import DeviceInfo, Measurement, Settings, Status

_FILETIME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.UTC)
_FILETIME_TICKS_PER_SECOND = 10_000_000
_READ_CHUNK = 4096
_ALL_LOG_PAGES = 0xFFFFFFFF
# The device switches on after its Power key has been held for about two seconds.
_POWER_KEY_HOLD_SECONDS = 4.0


class RadiaScanError(Exception):
    """Base class for errors raised by this library."""


class RadiaScanConnectionError(RadiaScanError):
    """The device is absent or stopped answering."""


class RadiaScanProtocolError(RadiaScanError):
    """The device answered, but not with what was expected."""


class RadiaScanClient:
    """Talks to one RadiaScan-701A over USB.

    All methods block. Call them from a worker thread, one at a time.
    """

    def __init__(self, usb_device: usb.core.Device, timeout_ms: int = 1000) -> None:
        self._usb = usb_device
        self._timeout_ms = timeout_ms
        self._next_sequence = 0

    # --- connection --------------------------------------------------------

    @classmethod
    def open(cls, backend=None, timeout_ms: int = 1000) -> RadiaScanClient:
        """Find the first RadiaScan on the bus and claim it."""
        try:
            usb_device = usb.core.find(
                idVendor=USB_VENDOR_ID, idProduct=USB_PRODUCT_ID, backend=backend
            )
        except usb.core.NoBackendError as err:
            raise RadiaScanConnectionError("libusb is not available") from err
        if usb_device is None:
            raise RadiaScanConnectionError("RadiaScan-701A not found on USB")

        client = cls(usb_device, timeout_ms)
        try:
            usb_device.set_configuration()
            usb.util.claim_interface(usb_device, 0)
        except usb.core.USBError as err:
            raise RadiaScanConnectionError(f"cannot claim the device: {err}") from err
        client._discard_pending_input()
        try:
            client._say_hello()
        except RadiaScanError:
            client.close()
            raise
        return client

    def close(self) -> None:
        try:
            usb.util.release_interface(self._usb, 0)
        except usb.core.USBError:
            pass  # the device is already gone
        usb.util.dispose_resources(self._usb)

    def _discard_pending_input(self) -> None:
        """Drop a reply left over from an interrupted earlier session."""
        try:
            while True:
                self._usb.read(ENDPOINT_IN, _READ_CHUNK, timeout=50)
        except usb.core.USBError:
            return

    def _say_hello(self) -> None:
        """Open a session with the device.

        A device that has just been switched on answers status and
        measurement requests right away, but refuses everything else
        (versions, settings, registers) until it has seen this request.
        """
        self._request(Command.HELLO, HELLO_PAYLOAD)

    # --- transport ---------------------------------------------------------

    def _request(self, command: Command, payload: bytes = b"") -> bytes:
        """Send one request and return the payload of its reply."""
        channel, sub_channel = command.value
        sequence = SEQUENCE_FIRST + self._next_sequence
        self._next_sequence = (self._next_sequence + 1) % SEQUENCE_COUNT

        body = bytes([channel, sub_channel, 0, sequence]) + payload
        try:
            self._usb.write(
                ENDPOINT_OUT, struct.pack("<I", len(body)) + body, timeout=self._timeout_ms
            )
            reply = self._read_message()
        except usb.core.USBError as err:
            raise RadiaScanConnectionError(f"USB transfer failed: {err}") from err

        if len(reply) < 4 or reply[0] != channel or reply[3] != REPLY_OK:
            raise RadiaScanProtocolError(f"{command.name}: unexpected reply {reply[:16].hex(' ')}")
        return reply[4:]

    def _read_message(self) -> bytes:
        """Read one length-prefixed message, however many packets it spans."""
        buffer = b""
        while len(buffer) < 4:
            buffer += bytes(self._usb.read(ENDPOINT_IN, _READ_CHUNK, timeout=self._timeout_ms))
        (length,) = struct.unpack_from("<I", buffer)
        while len(buffer) < 4 + length:
            buffer += bytes(self._usb.read(ENDPOINT_IN, _READ_CHUNK, timeout=self._timeout_ms))
        return buffer[4 : 4 + length]

    # --- registers ---------------------------------------------------------

    def read_register(self, register: Register) -> int:
        reply = self._request(Command.READ_REGISTER, struct.pack("<I", register))
        accepted, value = struct.unpack("<II", reply)
        if not accepted:
            raise RadiaScanProtocolError(f"register {register.name} is not readable")
        return value

    def write_register(self, register: Register, value: int) -> None:
        self._request(Command.WRITE_REGISTER, struct.pack("<II", register, value))

    # --- reading -----------------------------------------------------------

    def read_status(self) -> Status:
        (raw,) = struct.unpack("<I", self._request(Command.READ_STATUS))
        return Status(raw)

    def read_measurements(self) -> list[Measurement]:
        """Return the frames gathered since the previous call, oldest first.

        Frames are the records of the device's own event log, so the first
        call after a pause can return many, and a device whose log is full
        returns none until the log is erased (unless it erases old pages
        on its own; see "Erasing" in the log options on the device).
        """
        reply = self._request(Command.POLL_MEASUREMENTS, struct.pack("<I", 1))
        frames = reply[4:]
        if len(frames) % MEASUREMENT_FRAME_SIZE:
            raise RadiaScanProtocolError(f"odd measurement data length {len(frames)}")
        return [
            Measurement.from_frame(frames[start : start + MEASUREMENT_FRAME_SIZE])
            for start in range(0, len(frames), MEASUREMENT_FRAME_SIZE)
        ]

    def read_settings(self) -> Settings:
        block = self._request(Command.READ_SETTINGS)
        if len(block) != SETTINGS_SIZE:
            raise RadiaScanProtocolError(f"settings block is {len(block)} bytes")
        return Settings(block)

    def read_device_info(self) -> DeviceInfo:
        hardware_id = self._request(Command.HARDWARE_ID)[4:]
        bootloader, firmware = _parse_versions(self._request(Command.VERSIONS))
        return DeviceInfo(
            hardware_id=hardware_id.hex().upper(),
            firmware_version=firmware,
            bootloader_version=bootloader,
            model=_parse_model(self._request(Command.IDENTITY)),
        )

    def read_event_log_usage_percent(self) -> float:
        pages = self.read_register(Register.EVENT_LOG_PAGES)
        used = self.read_register(Register.EVENT_LOG_PAGES_USED)
        return 100.0 * used / pages if pages else 0.0

    # --- control -----------------------------------------------------------

    def set_mode(self, mode: Mode) -> None:
        """Switch the measurement mode. This restarts the measurement."""
        self.write_register(Register.MODE, mode)

    def set_gamma_display(self, display: GammaDisplay) -> None:
        self.write_register(Register.SUB_MODE, display)

    def restart_measurement(self) -> None:
        self.write_register(Register.RUN, 1)

    def set_sound(self, on: bool) -> None:
        self.write_register(Register.SOUND_ON, int(on))

    def set_screen(self, on: bool) -> None:
        self.write_register(Register.SCREEN_SLEEP, int(not on))

    def power_on(self) -> None:
        """Switch on a device that is plugged in but switched off.

        Holds the Power key the way a finger would, until the device reports
        that it is on. Does nothing to a device that is on already, because
        the same key would switch it off.
        """
        if self.read_status().powered:
            return
        self._request(Command.PRESS_KEY, struct.pack("<I", KEY_POWER))
        try:
            give_up_at = time.monotonic() + _POWER_KEY_HOLD_SECONDS
            while not self.read_status().powered and time.monotonic() < give_up_at:
                time.sleep(0.1)
        finally:
            self._request(Command.PRESS_KEY, struct.pack("<I", KEY_NONE))

    def erase_event_log(self) -> None:
        """Erase every page of the event log. The records are lost."""
        self._request(Command.ERASE_EVENT_LOG, struct.pack("<I", _ALL_LOG_PAGES))

    def write_settings(self, settings: Settings) -> None:
        self._request(Command.WRITE_SETTINGS, settings.to_bytes())

    def set_time(self, when: dt.datetime) -> None:
        """Set the device clock. ``when`` must be timezone-aware."""
        offset = when.utcoffset()
        if offset is None:
            raise ValueError("a timezone-aware datetime is required")
        filetime = int((when - _FILETIME_EPOCH).total_seconds() * _FILETIME_TICKS_PER_SECOND)
        offset_minutes = int(offset.total_seconds() // 60)
        self._request(Command.SET_TIME, struct.pack("<QiI", filetime, offset_minutes, 0))


def _parse_versions(reply: bytes) -> tuple[str, str]:
    """Return (bootloader, firmware) versions from a VERSIONS reply.

    The reply holds two records: u16 minor, u16 major, u8 length, build date.
    """
    versions = []
    position = 0
    for _ in range(2):
        minor, major, date_length = struct.unpack_from("<HHB", reply, position)
        versions.append(f"{major}.{minor}")
        position += 5 + date_length
    return versions[0], versions[1]


def _parse_model(reply: bytes) -> str:
    """Return the model name from an IDENTITY reply.

    After a u32 the reply holds two length-prefixed strings: the firmware
    file name and the model name.
    """
    position = 4
    position += 1 + reply[position]
    length = reply[position]
    return reply[position + 1 : position + 1 + length].rstrip(b"\0").decode("ascii", "replace")
