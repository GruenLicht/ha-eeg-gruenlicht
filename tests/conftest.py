"""Gemeinsame Test-Fixtures."""

import logging
import os
from unittest.mock import patch

import pytest
from homeassistant.core_config import Config

pytest_plugins = "pytest_homeassistant_custom_component"

# Die Testumgebung schaltet beim Laden alle Meldungen ab INFO ein, auch jede Datenbankabfrage.
# Hier nur Warnungen und Fehler zeigen, damit die Ausgabe der Tests lesbar bleibt.
logging.getLogger().setLevel(logging.WARNING)
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

# Zeitzone der Test-Instanz von Home Assistant. Ohne Angabe US/Pacific wie in den Vorgaben
# der Testumgebung. Mit EEG_TEST_TIME_ZONE (z. B. Pacific/Kiritimati) laufen die Tests in
# einer Zeitzone, in der schon der nächste Tag ist; so fällt auf, wenn ein Test den Tag
# aus der Zeitzone von Home Assistant nimmt statt aus der Wiener Zeit.
TEST_TIME_ZONE = os.environ.get("EEG_TEST_TIME_ZONE")


@pytest.fixture(autouse=True, scope="session")
def test_time_zone():
    if not TEST_TIME_ZONE:
        yield
        return
    original = Config.async_set_time_zone

    async def _set(self, time_zone_str: str) -> None:
        await original(self, TEST_TIME_ZONE if time_zone_str == "US/Pacific" else time_zone_str)

    with patch.object(Config, "async_set_time_zone", _set):
        yield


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
