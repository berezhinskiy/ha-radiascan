"""Decoded device data: status, measurements, settings, versions."""

from __future__ import annotations

import struct
from collections import deque
from dataclasses import dataclass

from .const import (
    ERROR_UNITS_PER_PERCENT,
    MEASUREMENT_FRAME_SIZE,
    MICROROENTGEN_PER_HOUR_PER_CPS,
    MICROROENTGEN_PER_MICROSIEVERT,
    SETTINGS_SIZE,
    STATUS_MODE_MASK,
    STATUS_MODE_SHIFT,
    STATUS_POWERED,
    STATUS_RESULT_MASK,
    STATUS_RESULT_SHIFT,
    STATUS_RUNNING,
    STATUS_SCREEN_SLEEPING,
    STATUS_SOUND_ON,
    STATUS_SUB_MODE_MASK,
    STATUS_SUB_MODE_SHIFT,
    TICKS_PER_SECOND,
    Mode,
    ResultState,
)

# The device stamps frames in 100 ns units. The epoch is not understood, so
# the stamp is only good for measuring the time between two frames.
_DEVICE_TIME_UNITS_PER_SECOND = 10_000_000


@dataclass(frozen=True)
class Status:
    """The status register, decoded."""

    raw: int

    @property
    def mode(self) -> Mode:
        return Mode((self.raw >> STATUS_MODE_SHIFT) & STATUS_MODE_MASK)

    @property
    def sub_mode(self) -> int:
        return (self.raw >> STATUS_SUB_MODE_SHIFT) & STATUS_SUB_MODE_MASK

    @property
    def powered(self) -> bool:
        """False for a device that is plugged in but switched off.

        Such a device still answers every request, with the measurement
        fields of the status left as they were.
        """
        return bool(self.raw & STATUS_POWERED)

    @property
    def measuring(self) -> bool:
        return self.powered and bool(self.raw & STATUS_RUNNING)

    @property
    def result_state(self) -> ResultState | None:
        """The device's verdict on the measurement; None if not recognised."""
        value = (self.raw >> STATUS_RESULT_SHIFT) & STATUS_RESULT_MASK
        return ResultState(value) if value in tuple(ResultState) else None

    @property
    def result_ready(self) -> bool:
        """True once the device has gathered enough pulses to show a value."""
        return self.powered and self.result_state not in (None, ResultState.NO_DATA)

    @property
    def screen_on(self) -> bool:
        return not self.raw & STATUS_SCREEN_SLEEPING

    @property
    def sound_on(self) -> bool:
        return bool(self.raw & STATUS_SOUND_ON)


@dataclass(frozen=True)
class Measurement:
    """One gamma measurement frame.

    While a gamma measurement runs, the device emits a frame every few
    seconds (the interval is a device setting). ``pulses`` and ``seconds``
    cover the current measurement from its start, so the dose rate here is
    an average that gets steadier, and slower to react, the longer it runs.
    """

    device_seconds: float
    pulses: int
    seconds: float
    dose_rate_error_percent: float
    dose_microroentgen: int
    dose_error_percent: float
    total_pulses: int

    @classmethod
    def from_frame(cls, frame: bytes) -> Measurement:
        if len(frame) != MEASUREMENT_FRAME_SIZE:
            raise ValueError(f"measurement frame must be {MEASUREMENT_FRAME_SIZE} bytes")
        # 8 bytes of header and 8 bytes of device time, then 21 u32 fields.
        (device_time,) = struct.unpack_from("<Q", frame, 8)
        fields = struct.unpack_from("<21I", frame, 16)
        return cls(
            device_seconds=device_time / _DEVICE_TIME_UNITS_PER_SECOND,
            pulses=fields[13],
            seconds=fields[14] / TICKS_PER_SECOND,
            dose_rate_error_percent=(fields[12] & 0xFFFF) / ERROR_UNITS_PER_PERCENT,
            dose_microroentgen=fields[15] & 0xFFFF,
            dose_error_percent=fields[16] / ERROR_UNITS_PER_PERCENT,
            total_pulses=fields[17],
        )

    @property
    def dose_rate_microsievert_per_hour(self) -> float | None:
        if self.seconds <= 0:
            return None
        counts_per_second = self.pulses / self.seconds
        microroentgen_per_hour = counts_per_second * MICROROENTGEN_PER_HOUR_PER_CPS
        return microroentgen_per_hour / MICROROENTGEN_PER_MICROSIEVERT

    @property
    def dose_microsievert(self) -> float:
        return self.dose_microroentgen / MICROROENTGEN_PER_MICROSIEVERT


def pulses_to_dose_rate(pulses: int, seconds: float) -> float:
    """Convert a pulse count over a time span to a dose rate in µSv/h."""
    return pulses / seconds * MICROROENTGEN_PER_HOUR_PER_CPS / MICROROENTGEN_PER_MICROSIEVERT


class PulseRateWindow:
    """Dose rate over the last N seconds, from the running pulse counter.

    The dose rate inside a frame averages the whole measurement and barely
    moves after hours of running. This window reacts within its length, at
    the price of more statistical noise.
    """

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window_seconds = window_seconds
        self._samples: deque[tuple[float, int]] = deque()

    def clear(self) -> None:
        self._samples.clear()

    def add(self, measurement: Measurement) -> None:
        time, pulses = measurement.device_seconds, measurement.total_pulses
        if self._samples:
            last_time, last_pulses = self._samples[-1]
            if (time, pulses) == (last_time, last_pulses):
                return  # the device sometimes repeats a frame
            # A counter or clock that went backwards, or a long silence,
            # means the earlier samples no longer describe the present.
            went_backwards = pulses < last_pulses or time <= last_time
            gap_too_long = time - last_time > self._window_seconds
            if went_backwards or gap_too_long:
                self.clear()
        self._samples.append((time, pulses))
        # Keep exactly one sample at or before the start of the window.
        while len(self._samples) > 1 and self._samples[1][0] <= time - self._window_seconds:
            self._samples.popleft()

    def _pulses_and_span(self) -> tuple[int, float] | None:
        """Pulses counted over the window, or None until it has filled."""
        if len(self._samples) < 2:
            return None
        (first_time, first_pulses), (last_time, last_pulses) = self._samples[0], self._samples[-1]
        span = last_time - first_time
        if span < self._window_seconds:
            return None
        return last_pulses - first_pulses, span

    @property
    def dose_rate_microsievert_per_hour(self) -> float | None:
        window = self._pulses_and_span()
        return pulses_to_dose_rate(*window) if window else None

    @property
    def counts_per_minute(self) -> float | None:
        window = self._pulses_and_span()
        return window[0] / window[1] * 60 if window else None


@dataclass(frozen=True)
class _Field:
    """Location of one setting inside the settings block."""

    byte: int
    bit: int
    width: int


class Settings:
    """The 120-byte device settings block.

    The device reads and writes the block as a whole. To change a setting,
    read the block, assign the attribute and write the block back. Bytes
    this class does not know about are kept as they were read.
    """

    _FIELDS = {
        "screen_contrast_percent": _Field(2, 0, 8),
        "screen_sleep": _Field(3, 0, 3),
        "led_brightness_percent": _Field(8, 0, 8),
        "leds_on": _Field(10, 0, 1),
        "sound_on": _Field(10, 1, 1),
        "click_sound_on": _Field(10, 2, 1),
        "button_sound_on": _Field(10, 3, 1),
        "alarm_sound": _Field(10, 4, 2),
        "alarm_1_microroentgen_per_hour": _Field(12, 0, 32),
        "alarm_2_microroentgen_per_hour": _Field(16, 0, 32),
        "gamma_recording_on": _Field(67, 0, 1),
        "gamma_recording_interval_seconds": _Field(72, 0, 32),
    }

    # Allowed values of the enumerated settings, in device order.
    SCREEN_SLEEP_SECONDS = (0, 15, 30, 120, 600)  # 0 means never
    SCREEN_CONTRAST_PERCENT = (100, 50, 35, 20, 10, 5, 0)  # shown as +3 .. -3
    LED_BRIGHTNESS_PERCENT = (0, 1, 2, 5, 12, 25, 50, 75, 100)
    ALARM_SOUND = ("off", "once", "continuous")

    def __init__(self, block: bytes) -> None:
        if len(block) != SETTINGS_SIZE:
            raise ValueError(f"settings block must be {SETTINGS_SIZE} bytes")
        object.__setattr__(self, "_block", bytearray(block))

    def to_bytes(self) -> bytes:
        return bytes(self._block)

    def __getattr__(self, name: str) -> int:
        field = self._field(name)
        value = int.from_bytes(self._block[field.byte : field.byte + 4], "little")
        return (value >> field.bit) & ((1 << field.width) - 1)

    def __setattr__(self, name: str, value: int) -> None:
        field = self._field(name)
        mask = (1 << field.width) - 1
        if not 0 <= int(value) <= mask:
            raise ValueError(f"{name}={value} does not fit in {field.width} bits")
        size = (field.bit + field.width + 7) // 8
        chunk = int.from_bytes(self._block[field.byte : field.byte + size], "little")
        chunk = (chunk & ~(mask << field.bit)) | (int(value) << field.bit)
        self._block[field.byte : field.byte + size] = chunk.to_bytes(size, "little")

    def _field(self, name: str) -> _Field:
        try:
            return self._FIELDS[name]
        except KeyError:
            raise AttributeError(name) from None

    def as_dict(self) -> dict[str, int]:
        return {name: getattr(self, name) for name in self._FIELDS}


@dataclass(frozen=True)
class DeviceInfo:
    """Identity of the device, read once after connecting."""

    hardware_id: str
    firmware_version: str
    bootloader_version: str
    model: str
