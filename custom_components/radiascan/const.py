"""Constants of the RadiaScan integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "radiascan"
MANUFACTURER = "AngioScan"
MODEL = "RadiaScan-701A"

# Config entry data.
CONF_SERIAL_NUMBER = "serial_number"

# Config entry options.
CONF_DOSE_RATE_UNIT = "dose_rate_unit"
CONF_SYNC_TIME = "sync_time"

UNIT_MICROSIEVERT_PER_HOUR = "μSv/h"
UNIT_NANOSIEVERT_PER_HOUR = "nSv/h"
DOSE_RATE_UNITS = [UNIT_MICROSIEVERT_PER_HOUR, UNIT_NANOSIEVERT_PER_HOUR]
DEFAULT_DOSE_RATE_UNIT = UNIT_MICROSIEVERT_PER_HOUR
DEFAULT_SYNC_TIME = True

UNIT_MICROSIEVERT = "μSv"
UNIT_MILLISIEVERT = "mSv"
UNIT_PULSES = "pulses"
UNIT_COUNTS_PER_MINUTE = "CPM"

# The device produces a measurement frame every 5 seconds by default, but it
# has to be polled more often than that: after about two seconds without a
# request it treats the next one as a new connection and turns its screen on.
# Polled every five seconds, the screen would never go dark, neither by its
# own timeout nor by the "Screen" switch.
UPDATE_INTERVAL = timedelta(seconds=1)

# Length of the window behind the "fast" dose rate.
FAST_DOSE_RATE_WINDOW_SECONDS = 60

# Values of the "State" sensor.
STATE_OFF = "off"
STATE_MEASURING = "measuring"
STATE_NORMAL = "normal"
STATE_ALARM_1 = "alarm_1"
STATE_ALARM_2 = "alarm_2"
