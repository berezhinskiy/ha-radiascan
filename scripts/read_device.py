"""Print everything the library can read from a connected RadiaScan-701A.

Sends read requests only. Run from the repository root:

    uv run --with pyusb python scripts/read_device.py
"""

import importlib.util
import sys
import time
from pathlib import Path

# Load the protocol library on its own, without Home Assistant installed.
_PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "radiascan" / "device"
_spec = importlib.util.spec_from_file_location(
    "radiascan_device", _PACKAGE / "__init__.py", submodule_search_locations=[str(_PACKAGE)]
)
device = importlib.util.module_from_spec(_spec)
sys.modules["radiascan_device"] = device
_spec.loader.exec_module(device)


def find_backend():
    """Use Homebrew's libusb on macOS, where pyusb does not find it itself."""
    import usb.backend.libusb1

    homebrew = Path("/opt/homebrew/lib/libusb-1.0.dylib")
    if homebrew.exists():
        return usb.backend.libusb1.get_backend(find_library=lambda _: str(homebrew))
    return None


def main() -> None:
    client = device.RadiaScanClient.open(backend=find_backend())
    try:
        print(client.read_device_info())
        status = client.read_status()
        print(
            f"status {status.raw:#x}: mode={status.mode.name} measuring={status.measuring} "
            f"result_ready={status.result_ready} screen_on={status.screen_on} sound_on={status.sound_on}"
        )
        print("settings", client.read_settings().as_dict())
        print(f"event log used: {client.read_event_log_usage_percent():.0f} %")

        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            for m in client.read_measurements():
                print(
                    f"dose rate {m.dose_rate_microsievert_per_hour:.4f} µSv/h ±{m.dose_rate_error_percent} % | "
                    f"dose {m.dose_microsievert:.2f} µSv ±{m.dose_error_percent} % | "
                    f"pulses {m.pulses} in {m.seconds:.0f} s | total {m.total_pulses}"
                )
            time.sleep(1)
    finally:
        client.close()


if __name__ == "__main__":
    main()
