"""Tests of the protocol decoding, using frames captured from a real device."""

import importlib.util
import sys
from pathlib import Path

import pytest

_PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "radiascan" / "device"


@pytest.fixture(scope="module")
def device():
    """The protocol library, loaded without Home Assistant."""
    pytest.importorskip("usb")
    spec = importlib.util.spec_from_file_location(
        "radiascan_device", _PACKAGE / "__init__.py", submodule_search_locations=[str(_PACKAGE)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["radiascan_device"] = module
    spec.loader.exec_module(module)
    return module


# A frame the vendor software displayed as
# "8.916 uR/h +- 6.1 %, dose 65.000 uR +- 2.4 %".
FRAME = bytes.fromhex(
    "0400010014000400"
    "0000000076a4d201"
    "001baf8c75da0800"
    "1e00000078000000"
    "80f0fa029ce0f505"
    "0000000000000000"
    "0020004005000000"
    "04000000a88e0400"
    "3d00010011040000"
    "341d060041001000"
    "18000000a51a0000"
    "00000000a51a0000"
    "00000000"
)

SETTINGS = bytes.fromhex(
    "0001140360280000"
    "3200e3011e000000"
    "7800000020a10700"
    "3f420f0005000f00"
    "04002f752f750500"
    "0f002f752f750500"
    "0a00fc0000000000"
    "0000fc0000000000"
    "0000fcfd01000000"
    "0500000000000000"
    "0000000001000000"
    "0000000000000100"
    "0000000000000000"
    "0100000000000000"
    "0000010001000000"
)


def test_measurement_matches_vendor_software(device):
    measurement = device.Measurement.from_frame(FRAME)
    assert measurement.pulses == 1041
    assert measurement.seconds == pytest.approx(4006.92)
    assert measurement.dose_rate_microsievert_per_hour == pytest.approx(0.08916, abs=2e-5)
    assert measurement.dose_rate_error_percent == 6.1
    assert measurement.dose_microsievert == 0.65
    assert measurement.dose_error_percent == 2.4
    assert measurement.total_pulses == 6821


def test_settings_decode(device):
    settings = device.Settings(SETTINGS)
    assert settings.screen_sleep == 3
    assert settings.led_brightness_percent == 50
    assert settings.alarm_sound == 2
    assert settings.click_sound_on == 0
    assert settings.alarm_1_microroentgen_per_hour == 30
    assert settings.alarm_2_microroentgen_per_hour == 120
    assert settings.gamma_recording_interval_seconds == 5


def test_settings_change_touches_only_its_field(device):
    settings = device.Settings(SETTINGS)
    settings.click_sound_on = 1
    settings.alarm_1_microroentgen_per_hour = 40
    changed = settings.to_bytes()
    different = [i for i in range(len(SETTINGS)) if changed[i] != SETTINGS[i]]
    assert different == [10, 12]
    assert changed[10] == SETTINGS[10] | 0b100
    assert device.Settings(changed).alarm_1_microroentgen_per_hour == 40


def test_settings_reject_out_of_range(device):
    settings = device.Settings(SETTINGS)
    with pytest.raises(ValueError):
        settings.alarm_sound = 4


def test_status_decode(device):
    status = device.Status(0x128106)
    assert status.mode is device.Mode.GAMMA
    assert status.measuring and status.result_ready and status.sound_on
    assert not status.screen_on
    assert device.Status(0x108706).mode is device.Mode.SEARCH


def test_result_state(device):
    # Values seen on a real device.
    assert device.Status(0x118106).result_state is device.ResultState.NO_DATA
    assert not device.Status(0x118106).result_ready
    assert device.Status(0x128106).result_state is device.ResultState.NORMAL
    assert device.Status(0x138106).result_state is device.ResultState.ALARM_1
    assert device.Status(0x138106).result_ready
    assert device.Status(0x140106).result_state is device.ResultState.ALARM_2


def _frame(device, seconds, total_pulses):
    return device.Measurement(
        device_seconds=seconds,
        pulses=0,
        seconds=0,
        dose_rate_error_percent=0,
        dose_microroentgen=0,
        dose_error_percent=0,
        total_pulses=total_pulses,
    )


def test_pulse_rate_window(device):
    window = device.PulseRateWindow(60)
    for step in range(12):  # 55 seconds: not enough yet
        window.add(_frame(device, 1000 + step * 5, 500 + step * 2))
    assert window.dose_rate_microsievert_per_hour is None

    window.add(_frame(device, 1060, 524))  # 24 pulses in 60 s
    assert window.counts_per_minute == pytest.approx(24)
    assert window.dose_rate_microsievert_per_hour == pytest.approx(24 / 60 * 34.32 / 100)

    window.add(_frame(device, 1065, 3))  # the counter went back: start over
    assert window.dose_rate_microsievert_per_hour is None


def test_pulse_rate_window_ignores_repeated_frame(device):
    window = device.PulseRateWindow(60)
    window.add(_frame(device, 1000, 500))
    window.add(_frame(device, 1060, 524))
    window.add(_frame(device, 1060, 524))
    assert window.counts_per_minute == pytest.approx(24)


class FakeUsbDevice:
    """A device that, like a freshly switched on one, wants a hello first."""

    def __init__(self):
        self.said_hello = False
        self.requests = []
        self._pending = b""

    def set_configuration(self):
        pass

    def write(self, endpoint, data, timeout=None):
        channel, sub_channel = data[4], data[5]
        self.requests.append((channel, sub_channel))
        if (channel, sub_channel) == (0x07, 0x00):
            self.said_hello = True
            reply = bytes.fromhex("07000080 32ff01ff 00200010")
        elif (channel, sub_channel) == (0x05, 0x00):
            reply = bytes.fromhex("05000080 06811200")
        elif not self.said_hello:
            reply = bytes.fromhex("060000e0")  # refused
        else:
            reply = bytes([channel, sub_channel, 0x00, 0x80])
        self._pending = len(reply).to_bytes(4, "little") + reply

    def read(self, endpoint, size, timeout=None):
        import usb.core

        if not self._pending:
            raise usb.core.USBTimeoutError("timeout")
        data, self._pending = self._pending, b""
        return data


def test_client_says_hello_before_anything_else(device, monkeypatch):
    usb_device = FakeUsbDevice()
    monkeypatch.setattr("usb.core.find", lambda **kwargs: usb_device)
    monkeypatch.setattr("usb.util.claim_interface", lambda *args: None)
    monkeypatch.setattr("usb.util.release_interface", lambda *args: None)
    monkeypatch.setattr("usb.util.dispose_resources", lambda *args: None)

    client = device.RadiaScanClient.open()
    assert usb_device.requests == [(0x07, 0x00)]

    # A request the device refuses until a session is open.
    client.write_settings(device.Settings(SETTINGS))
    assert client.read_status().raw == 0x128106
    client.close()


def test_screen_image_decode(device):
    width, height = 160, 128
    blue, red, white = 0x001F, 0xF800, 0xFFFF
    # Three different pixels, then the rest of the screen in one colour. A
    # token counts up to 4095 pixels, so the rest takes several runs.
    words = [3 << 4 | 0, blue, red, white]
    left = width * height - 3
    while left:
        run = min(left, 4095)
        words += [run << 4 | 1, blue]
        left -= run
    stream = b"".join(word.to_bytes(2, "little") for word in words)

    screen = device.ScreenImage.from_stream(stream)

    assert screen.pixels[:4] == (blue, red, white, blue)
    assert len(screen.pixels) == width * height
    png = screen.to_png(scale=2)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert int.from_bytes(png[16:20], "big") == width * 2
    assert int.from_bytes(png[20:24], "big") == height * 2


def test_screen_image_rejects_a_short_stream(device):
    with pytest.raises(ValueError):
        device.ScreenImage.from_stream((10 << 4 | 1).to_bytes(2, "little") + b"\x1f\x00")
