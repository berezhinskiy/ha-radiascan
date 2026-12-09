"""Protocol constants of the RadiaScan-701A dosimeter.

Everything here was recovered from USB captures of the vendor software
and from the register map shipped with it (``RS.SFR``, ``rs-x01.cbm``).
"""

from __future__ import annotations

from enum import Enum, IntEnum

# --- USB -------------------------------------------------------------------

USB_VENDOR_ID = 0x0483
USB_PRODUCT_ID = 0xA021
ENDPOINT_OUT = 0x02
ENDPOINT_IN = 0x81

# --- Framing ---------------------------------------------------------------
#
# Every message, in both directions, looks like this:
#
#     u32 length | channel | sub-channel | 0x00 | sequence | payload
#
# ``length`` counts everything after itself. Requests carry a rolling
# sequence byte; replies carry a fixed marker instead.

SEQUENCE_FIRST = 0x80
SEQUENCE_COUNT = 0x20
REPLY_OK = 0x80

# Payload of the HELLO request, as the vendor software sends it. It looks
# like the protocol version the host speaks; the device answers with its own.
HELLO_PAYLOAD = bytes([0x01, 0xFF, 0x12, 0xFF])


class Command(Enum):
    """Request types; the value is the (channel, sub-channel) pair."""

    POLL_MEASUREMENTS = (0x00, 0x0A)
    IDENTITY = (0x01, 0x01)
    WRITE_SETTINGS = (0x02, 0x09)
    PRESS_KEY = (0x02, 0x0A)
    READ_SETTINGS = (0x03, 0x09)
    SET_TIME = (0x03, 0x0A)
    READ_STATUS = (0x05, 0x00)
    HELLO = (0x07, 0x00)
    ERASE_EVENT_LOG = (0x07, 0x0A)
    VERSIONS = (0x0A, 0x00)
    HARDWARE_ID = (0x0B, 0x00)
    READ_REGISTER = (0x24, 0x08)
    WRITE_REGISTER = (0x25, 0x08)


# Keys of the device, as sent with ``Command.PRESS_KEY``. A key stays pressed
# until ``KEY_NONE`` is sent.
KEY_NONE = 0
KEY_POWER = 1

# --- Registers -------------------------------------------------------------


class Register(IntEnum):
    """Addresses of the device registers this library uses."""

    STATUS = 0x10000
    MODE = 0x10001
    SUB_MODE = 0x10002
    RUN = 0x10003
    SOUND_ON = 0x10004
    SCREEN_SLEEP = 0x10006
    EVENT_LOG_PAGES = 0x10030
    EVENT_LOG_PAGES_USED = 0x10031


class Mode(IntEnum):
    """Measurement modes, as written to ``Register.MODE``."""

    GAMMA = 0
    BETA = 1
    DETECTION = 2
    SEARCH = 3
    ALPHA = 4


class GammaDisplay(IntEnum):
    """What the device screen shows in gamma mode (``Register.SUB_MODE``)."""

    DOSE_RATE = 0
    DOSE = 1


class ResultState(IntEnum):
    """What the device makes of the current measurement.

    The same thing the device shows with its screen caption, LED and sound.
    """

    NO_DATA = 1
    NORMAL = 2
    ALARM_1 = 3
    ALARM_2 = 4


# Bits of the status register.
STATUS_RUNNING = 1 << 2
STATUS_POWERED = 1 << 8
STATUS_MODE_SHIFT = 9
STATUS_MODE_MASK = 0b111
STATUS_SUB_MODE_SHIFT = 12
STATUS_SUB_MODE_MASK = 0b11
STATUS_SCREEN_SLEEPING = 1 << 15
STATUS_RESULT_SHIFT = 16
STATUS_RESULT_MASK = 0b1111
STATUS_SOUND_ON = 1 << 20

# --- Measurements ----------------------------------------------------------

MEASUREMENT_FRAME_SIZE = 100
SETTINGS_SIZE = 120

# The device counts time in 10 ms ticks.
TICKS_PER_SECOND = 100

# Detector sensitivity. The device reports raw pulses and time; the vendor
# software turns them into a dose rate with this factor (fitted against the
# values that software displays, about 104.9 pulses per microroentgen).
MICROROENTGEN_PER_HOUR_PER_CPS = 34.32

# The device works in roentgen internally, whatever unit its screen shows.
MICROROENTGEN_PER_MICROSIEVERT = 100.0

# Errors are reported in tenths of a percent.
ERROR_UNITS_PER_PERCENT = 10
