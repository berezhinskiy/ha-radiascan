"""Sets the integration up in Home Assistant against a fake dosimeter."""

import time
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.components.image import async_get_image
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.radiascan.const import CONF_SCREEN_REFRESH_SECONDS, DOMAIN
from custom_components.radiascan.device import (
    DeviceInfo,
    Measurement,
    Mode,
    ScreenImage,
    Settings,
    Status,
)

from .test_device_models import SETTINGS

HARDWARE_ID = "0123456789ABCDEF01234567"


class FakeClient:
    """Stands in for the USB client and remembers what it was told."""

    def __init__(self) -> None:
        self.status = 0x120106  # gamma, measuring, result ready, screen on, sound on
        self.settings = bytearray(SETTINGS)
        self.total_pulses = 1000
        self.device_seconds = 5000.0
        self.dose_microroentgen = 125
        self.commands: list[tuple] = []
        self.sends_frames = True
        self.screen_colour = 0x001F  # all blue

    def close(self) -> None:
        pass

    def read_device_info(self) -> DeviceInfo:
        return DeviceInfo(HARDWARE_ID, "4.20", "3.21", "AngioScan RS-701 (v3)")

    def read_status(self) -> Status:
        return Status(self.status)

    def read_settings(self) -> Settings:
        return Settings(bytes(self.settings))

    def read_measurements(self) -> list[Measurement]:
        if not self.sends_frames:
            return []
        self.total_pulses += 2
        self.device_seconds += 5
        return [
            Measurement(
                device_seconds=self.device_seconds,
                pulses=300,
                seconds=1000.0,
                dose_rate_error_percent=11.5,
                dose_microroentgen=self.dose_microroentgen,
                dose_error_percent=1.8,
                total_pulses=self.total_pulses,
            )
        ]

    def read_event_log_usage_percent(self) -> float:
        return 100.0

    def write_settings(self, settings: Settings) -> None:
        self.settings = bytearray(settings.to_bytes())

    def set_time(self, when) -> None:
        self.commands.append(("set_time",))

    def set_sound(self, on: bool) -> None:
        self.commands.append(("set_sound", on))

    def set_mode(self, mode: Mode) -> None:
        self.commands.append(("set_mode", mode))

    def restart_measurement(self) -> None:
        self.commands.append(("restart",))

    def read_screen(self) -> ScreenImage:
        return ScreenImage((self.screen_colour,) * (160 * 128))

    def erase_event_log(self) -> None:
        self.commands.append(("erase_event_log",))


@pytest.fixture
async def fake_client(hass):
    client = FakeClient()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=HARDWARE_ID, data={})
    entry.add_to_hass(hass)
    with patch("custom_components.radiascan.coordinator.RadiaScanClient.open", return_value=client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield client
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_entities(hass, fake_client):
    assert fake_client.commands == [("set_time",)]

    dose_rate = hass.states.get("sensor.radiascan_701a_dose_rate")
    assert float(dose_rate.state) == pytest.approx(300 / 1000 * 34.32 / 100)
    assert dose_rate.attributes["unit_of_measurement"] == "μSv/h"
    assert hass.states.get("sensor.radiascan_701a_dose_rate_error").state == "11.5"
    assert hass.states.get("sensor.radiascan_701a_dose").state == "1.25"
    assert hass.states.get("sensor.radiascan_701a_state").state == "normal"
    assert hass.states.get("binary_sensor.radiascan_701a_alarm_level_1").state == "off"
    assert hass.states.get("binary_sensor.radiascan_701a_alarm_level_2").state == "off"
    assert hass.states.get("select.radiascan_701a_mode").state == "gamma"
    assert hass.states.get("switch.radiascan_701a_all_sounds").state == "on"
    assert hass.states.get("switch.radiascan_701a_screen").state == "on"
    assert hass.states.get("number.radiascan_701a_alarm_threshold_1").state == "0.3"
    assert hass.states.get("select.radiascan_701a_screen_timeout").state == "120"
    assert hass.states.get("binary_sensor.radiascan_701a_measuring").state == "on"


async def test_commands(hass, fake_client):
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.radiascan_701a_all_sounds"}, blocking=True
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.radiascan_701a_mode", "option": "search"},
        blocking=True,
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.radiascan_701a_restart_measurement"}, blocking=True
    )
    assert fake_client.commands[1:] == [
        ("set_sound", False),
        ("set_mode", Mode.SEARCH),
        ("restart",),
    ]


async def test_switched_off_device_is_shown_as_off(hass, fake_client):
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data
    fake_client.status = 0x110006  # plugged in, switched off
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.radiascan_701a_state").state == "off"
    assert hass.states.get("binary_sensor.radiascan_701a_measuring").state == "off"
    assert hass.states.get("sensor.radiascan_701a_dose_rate").state == "unknown"


async def _screen_state_after(hass, seconds_since_setup: float) -> str:
    """Poll the device at the given time and return the state of the screen image."""
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data
    later = time.monotonic() + seconds_since_setup
    with patch("custom_components.radiascan.coordinator.time.monotonic", return_value=later):
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    return hass.states.get("image.radiascan_701a_screen").state


async def test_screen_image_follows_the_device_screen(hass, fake_client):
    first_shown = await _screen_state_after(hass, 1)
    image = await async_get_image(hass, "image.radiascan_701a_screen")
    assert image.content_type == "image/png"
    assert image.content.startswith(b"\x89PNG")

    # An unchanged screen is not announced as a new picture.
    assert await _screen_state_after(hass, 2) == first_shown

    fake_client.screen_colour = 0xF800  # all red
    assert await _screen_state_after(hass, 3) != first_shown
    assert (await async_get_image(hass, "image.radiascan_701a_screen")).content != image.content


async def test_screen_is_read_as_often_as_the_options_say(hass):
    client = FakeClient()
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=HARDWARE_ID,
        data={},
        options={CONF_SCREEN_REFRESH_SECONDS: 30},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.radiascan.coordinator.RadiaScanClient.open", return_value=client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        first_shown = await _screen_state_after(hass, 1)

        client.screen_colour = 0xF800
        assert await _screen_state_after(hass, 20) == first_shown
        assert await _screen_state_after(hass, 31) != first_shown

        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_retired_switch_on_button_is_removed(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=HARDWARE_ID, data={})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN, f"{HARDWARE_ID}_power_on", config_entry=entry, suggested_object_id="old"
    )
    with patch(
        "custom_components.radiascan.coordinator.RadiaScanClient.open", return_value=FakeClient()
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert registry.async_get_entity_id("button", DOMAIN, f"{HARDWARE_ID}_power_on") is None
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_event_log_is_shown_and_can_be_erased(hass, fake_client):
    assert hass.states.get("sensor.radiascan_701a_event_log_usage").state == "100.0"

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.radiascan_701a_erase_event_log"}, blocking=True
    )

    assert fake_client.commands[-1] == ("erase_event_log",)


async def test_settings_are_changed_in_place(hass, fake_client):
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.radiascan_701a_alarm_threshold_1", "value": 0.4},
        blocking=True,
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.radiascan_701a_screen_timeout", "option": "15"},
        blocking=True,
    )
    settings = Settings(bytes(fake_client.settings))
    assert settings.alarm_1_microroentgen_per_hour == 40
    assert settings.screen_sleep == 1
    assert settings.alarm_2_microroentgen_per_hour == 120


async def test_threshold_order_is_enforced(hass, fake_client):
    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": "number.radiascan_701a_alarm_threshold_1", "value": 5.0},
            blocking=True,
        )


@pytest.mark.parametrize(
    ("status", "state", "alarm_1", "alarm_2"),
    [
        (0x118106, "measuring", "off", "off"),
        (0x128106, "normal", "off", "off"),
        (0x138106, "alarm_1", "on", "off"),
        (0x148106, "alarm_2", "on", "on"),
    ],
)
async def test_state_and_alarms_follow_the_device(
    hass, fake_client, status, state, alarm_1, alarm_2
):
    fake_client.status = status
    await hass.config_entries.async_entries("radiascan")[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.radiascan_701a_state").state == state
    assert hass.states.get("binary_sensor.radiascan_701a_alarm_level_1").state == alarm_1
    assert hass.states.get("binary_sensor.radiascan_701a_alarm_level_2").state == alarm_2


async def test_no_dose_rate_while_measuring(hass, fake_client):
    fake_client.status = 0x118106  # still collecting pulses, no result yet
    await hass.config_entries.async_entries("radiascan")[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.radiascan_701a_dose_rate").state == "unknown"


async def test_no_dose_rate_when_the_device_stops_sending_measurements(hass, fake_client, caplog):
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data
    now = 1000.0

    async def dose_rate_after(seconds: float) -> str:
        nonlocal now
        now += seconds
        with patch("custom_components.radiascan.coordinator.time.monotonic", return_value=now):
            await coordinator.async_refresh()
        await hass.async_block_till_done()
        return hass.states.get("sensor.radiascan_701a_dose_rate").state

    assert await dose_rate_after(1) != "unknown"

    # The device still answers and reports a result, but sends no frames.
    fake_client.sends_frames = False
    assert await dose_rate_after(59) != "unknown"
    assert await dose_rate_after(2) == "unknown"
    assert "sent no measurement" in caplog.text
    assert hass.states.get("sensor.radiascan_701a_dose").state == "unknown"

    fake_client.sends_frames = True
    assert await dose_rate_after(1) != "unknown"


async def test_dose_per_period(hass, fake_client, freezer):
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data

    async def dose_after(microroentgen: int) -> tuple[float, float, float]:
        fake_client.dose_microroentgen = microroentgen
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        return tuple(
            float(hass.states.get(f"sensor.radiascan_701a_dose_{period}").state)
            for period in ("today", "this_month", "this_year")
        )

    # Only what is added while the sensors exist counts, not the running total.
    assert await dose_after(125) == (0, 0, 0)
    assert await dose_after(175) == pytest.approx((0.5, 0.5, 0.0005))

    freezer.tick(86400)  # the next day: the daily sensor starts over
    assert await dose_after(175) == pytest.approx((0, 0.5, 0.0005))
    assert await dose_after(200) == pytest.approx((0.25, 0.75, 0.00075))

    # The device counter started over: nothing is added, nothing is lost.
    assert await dose_after(10) == pytest.approx((0.25, 0.75, 0.00075))
    assert await dose_after(30) == pytest.approx((0.45, 0.95, 0.00095))


async def test_dose_per_period_ignores_the_device_catching_up(hass, fake_client):
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data

    async def dose_today_after(microroentgen: int) -> float:
        fake_client.dose_microroentgen = microroentgen
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        return float(hass.states.get("sensor.radiascan_701a_dose_today").state)

    before_restart = await dose_today_after(317)

    # A restarted device starts below its saved dose and climbs back to it.
    for microroentgen in range(283, 318):
        assert await dose_today_after(microroentgen) == pytest.approx(before_restart)

    assert await dose_today_after(318) == pytest.approx(before_restart + 0.01)


async def test_dose_per_period_survives_a_restart(hass, fake_client):
    entry = hass.config_entries.async_entries("radiascan")[0]

    async def dose_today_after(microroentgen: int) -> float:
        fake_client.dose_microroentgen = microroentgen
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        return float(hass.states.get("sensor.radiascan_701a_dose_today").state)

    assert await dose_today_after(175) == pytest.approx(0.5)

    # While Home Assistant is away the device keeps counting.
    fake_client.dose_microroentgen = 200
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert await dose_today_after(200) == pytest.approx(0.75)


async def test_dose_per_period_has_no_float_noise(hass, fake_client):
    coordinator = hass.config_entries.async_entries("radiascan")[0].runtime_data
    start = fake_client.dose_microroentgen

    # Added up one device step (0.01 µSv) at a time, plain floats drift to
    # values like 0.0399999999999998.
    for steps in range(1, 200):
        fake_client.dose_microroentgen = start + steps
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        dose_today = hass.states.get("sensor.radiascan_701a_dose_today").state
        assert dose_today == str(steps / 100)
