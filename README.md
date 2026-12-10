# RadiaScan for Home Assistant

A Home Assistant integration for the **RadiaScan-701A** dosimeter-radiometer
(AngioScan). It talks to the device directly over USB: no vendor software, no
Windows machine, no cloud.

The USB protocol is not documented by the vendor. It was worked out from USB
captures of the vendor's Windows software; see [Protocol](#protocol).

<p align="center">
  <img src="https://raw.githubusercontent.com/berezhinskiy/ha-radiascan/main/assets/screen.png" width="480" alt="The device screen as the integration shows it in Home Assistant">
</p>

> **Status: early.** Reading is verified on one device with firmware 4.20.
> Treat the control entities as experimental and please report what you see.

## What you get

<table>
  <tr valign="top">
    <td><img src="https://raw.githubusercontent.com/berezhinskiy/ha-radiascan/main/assets/sensors.png" width="270" alt="Sensors of the device in Home Assistant"></td>
    <td><img src="https://raw.githubusercontent.com/berezhinskiy/ha-radiascan/main/assets/controls.png" width="270" alt="Controls of the device in Home Assistant"></td>
    <td><img src="https://raw.githubusercontent.com/berezhinskiy/ha-radiascan/main/assets/configuration.png" width="270" alt="Settings of the device in Home Assistant"></td>
  </tr>
</table>

**Measurements**

| Entity | Unit | Notes |
| --- | --- | --- |
| Dose rate | µSv/h | The value on the device screen: an average since the measurement started |
| Dose rate (last minute) | µSv/h | Computed from the pulse counter over a 60 s window; reacts fast, noisier |
| Dose rate error | % | Statistical error of the dose rate, reported by the device; shrinks as the measurement runs |
| Dose | µSv | Accumulated dose |
| Dose today, Dose this month | µSv | Dose since the start of the current day or month |
| Dose this year | mSv | Dose since the start of the current year |
| State | switched off / measuring / normal / alarm 1 / alarm 2 | What the device itself reports. "Switched off" is a device that is plugged in but not switched on: it still answers over USB. "Measuring" means it is still collecting pulses and has no result yet (about a minute at background level, also after every restart) |
| Alarm level 1, Alarm level 2 | on / off | Binary sensors for the device's own two alarms, the ones behind its LED and sound. Level 1 stays on while level 2 is active |

Disabled by default: Pulses (the raw Geiger tube pulse counter), Count rate (CPM) and the diagnostic sensors (dose
error, measurement duration). Event log usage is a diagnostic sensor that is
enabled.

**Screen**

An image entity with a copy of the device screen (160 × 128 pixels). The
device keeps drawing while its screen is dark, so the copy stays current with
the screen switched off. Put it on a dashboard with a picture entity card.

The screen is read every second by default. It has a clock, so every reading
is a new picture, and Home Assistant records a new state of the entity each
time: the time of the reading, not the picture itself. To keep that noise out
of the database, do one of the two:

- exclude the entity from the recorder:

  ```yaml
  recorder:
    exclude:
      entities:
        - image.radiascan_701a_screen
  ```

- or raise *Screen image refresh interval* in the integration options.

**Controls**

- Mode: gamma, search, detection, beta, alpha
- Screen switch
- Restart measurement button
- Erase event log button (the records are lost; see "Good to know")
- What the screen shows in gamma mode: dose rate or dose

**Device settings**

- Alarm thresholds 1 and 2
- All sounds (the master switch), pulse sound (the click on every registered pulse), button sound, alarm sound
- LEDs, LED brightness, screen timeout
- Disabled by default: screen contrast, recording interval

The dose rate unit can be switched to nSv/h in the integration options. The
same place has the refresh interval of the screen image and whether the
device clock is set on connect.

## Requirements

- A RadiaScan-701A connected by USB to the machine that runs Home Assistant.
  On Home Assistant OS in a virtual machine, pass the USB device
  (`0483:a021`) through to the VM.
- The device in **gamma** mode with periodic recording enabled (the factory
  default). Measurements arrive only in this mode.

<!-- ha-marketplace:exclude-start -->
## Installation

### Home Assistant Marketplace

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=berezhinskiy&repository=ha-radiascan&category=integration)

The Marketplace is built into Home Assistant 2026.11 and later. Use the
button above, or add the repository by hand:

1. Go to *Settings → Marketplace* and select **Add from link**.
2. Enter `berezhinskiy/ha-radiascan` and select **Add**. The Marketplace asks
   you to connect a GitHub account the first time you add a repository from a
   link.
3. Open **RadiaScan** in the list and select **Install**.

Updates then show up under *Settings → Updates*.

### HACS

On Home Assistant older than 2026.11: HACS → menu → *Custom repositories*,
add `https://github.com/berezhinskiy/ha-radiascan` with the type
*Integration*, install **RadiaScan** and restart Home Assistant.

### Manual

Copy `custom_components/radiascan` into the `custom_components` directory of
your Home Assistant configuration and restart.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=radiascan)

*Settings → Devices & services → Add integration → RadiaScan.* The
device is found automatically. The serial number field is optional: the
number is printed on the device and cannot be read over USB.

## Good to know

- **Two dose rates, on purpose.** The device averages from the start of a
  measurement, so after hours of running its value hardly moves. Use *Dose
  rate (last minute)* and the alarm sensors for automations, *Dose rate* for a calm
  graph.
- **Changing the mode or restarting the measurement clears the statistics.**
  The error starts again from ±99 %.
- **Beta and alpha modes need a person at the device** (two measurements,
  with and without the filter). For unattended monitoring use gamma.
- **Running 24/7?** Turn the screen off; the OLED wears out.
- **Measurements that stop: a full event log.** The measurements the
  integration reads are the records of the device's own event log (60 pages,
  about three and a half hours at a 5 second interval). A device set to
  erase the log by hand stops writing records when the log is full: it keeps
  counting and answering, but sends no new measurements. After a minute of
  that the measurement sensors become *unknown* instead of showing the last
  value, and a warning is logged. Press **Erase event log**, and to keep it
  from happening again set the device to erase old pages on its own: on the
  device, *Log → Options → Erasing → Auto*. The *Event log usage* sensor shows
  how full the log is.
- **Units.** The device works in roentgen internally whatever its screen
  shows. The integration always converts to sievert (100 µR = 1 µSv).
- **Sensitivity.** Pulses are converted with a factor of about 104.9 pulses
  per µR, fitted to the vendor software's output on one device. Another unit
  may be calibrated slightly differently.

## Protocol

The device is a vendor-class USB device (`0483:a021`) with two bulk
endpoints. Every message is `u32 length | channel | sub-channel | 0 |
sequence | payload`. The integration uses these requests:

| Request | Purpose |
| --- | --- |
| `07 00` | Open a session. A device that has just been switched on refuses most requests until it gets this one |
| `00 0a` | Collect queued measurement frames |
| `05 00` | Read the status register |
| `24 08` / `25 08` | Read / write a register (mode, run, sound, screen) |
| `03 09` / `02 09` | Read / write the 120-byte settings block |
| `03 0a` | Set the clock |
| `0a 00`, `0b 00`, `01 01` | Versions, hardware ID, model |

The protocol code lives in
[`custom_components/radiascan/device`](custom_components/radiascan/device)
and does not depend on Home Assistant. To try it from a terminal:

```bash
uv run --with pyusb python scripts/read_device.py
```

The script only reads.

## Not supported

Calibration data, reading back the device's own event log, firmware
update, schedules, and the settings of the beta, alpha, detection and search
modes.

## Disclaimer

This is a hobby project, not affiliated with the device's manufacturer. Do
not rely on it for safety decisions.

## License

[MIT](LICENSE)
