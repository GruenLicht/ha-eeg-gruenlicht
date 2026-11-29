"""Gemeinsame Test-Fixtures."""

from unittest.mock import patch

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Custom Integrations laden; der Recorder muss vor hass stehen (Stufe 2)."""
    yield


@pytest.fixture(autouse=True)
def fast_poll():
    """Pairing-Status ohne Wartezeit abfragen."""
    with (
        patch("custom_components.eeg_gruenlicht.config_flow.PAIR_POLL_SECONDS", 0),
        patch("custom_components.eeg_gruenlicht.statistics.REQUEST_PAUSE", 0),
    ):
        yield


API = "https://api.eeg-gruenlicht.at/api"


def mock_new_endpoints(aioclient_mock) -> None:
    """Endpunkte ab 0.5.0 mit neutralen Antworten (nach dem Vertrag der API).

    Wer eine andere Antwort braucht, registriert sie vorher: es gilt die erste passende.
    """
    aioclient_mock.get(f"{API}/energy/daily", json={"scope": "member", "unit": "kWh", "days": []})
    aioclient_mock.get(f"{API}/eeg/surplus-forecast", status=404, json={"reason": "no_forecast"})
    aioclient_mock.put(f"{API}/home-assistant/live-generation", json={"accepted": 0, "rejected": []})
    aioclient_mock.delete(f"{API}/home-assistant/live-generation", status=204)
