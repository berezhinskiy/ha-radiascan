"""Shared test setup."""

import pytest

try:
    import pytest_homeassistant_custom_component  # noqa: F401
except ImportError:  # the protocol tests run without Home Assistant
    pass
else:

    @pytest.fixture(autouse=True)
    def auto_enable_custom_integrations(enable_custom_integrations):
        """Let Home Assistant load the integration from custom_components."""
