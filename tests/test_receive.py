"""Nur Empfang: Tageswerte (eigenes Konto und ganze EEG) und Überschuss-Vorschau."""

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eeg_gruenlicht.api import DeviceKey
from custom_components.eeg_gruenlicht.const import DOMAIN
from custom_components.eeg_gruenlicht.live import floor_quarter

from .conftest import mock_new_endpoints
from .test_profile import MEMBER

BASE = "https://api.eeg-gruenlicht.at/api"


def _day(date: str, complete: bool, share, consumption=8.0) -> dict:
    return {
        "date": date, "consumptionKwh": consumption, "fromEegKwh": 2.0, "fromGridKwh": 6.0,
        "productionKwh": 12.5, "toEegKwh": 4.0, "toGridKwh": 8.5, "eegShare": share, "complete": complete,
    }


def _forecast(start_offset_quarters: int = -1, surpluses=(1.0, 5.0, 6.0, 2.0, 7.0)) -> dict:
    now = dt_util.utcnow()
    first = floor_quarter(now) + timedelta(minutes=15 * start_offset_quarters)
    points = [
        {
            "start": (first + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "productionKw": 20.0 + i, "consumptionKw": 20.0 + i - s, "surplusKw": s,
            "source": "nowcast", "method": "radiation",
        }
        for i, s in enumerate(surpluses)
    ]
    return {
        "generatedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "intervalMinutes": 15, "unit": "kW",
        "from": points[0]["start"],
        "until": (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "points": points,
    }


async def _setup(hass: HomeAssistant, aioclient_mock, options: dict | None = None) -> MockConfigEntry:
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.get(f"{BASE}/energy", json={"buckets": [], "coverage": {}})
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    mock_new_endpoints(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="M-1",
        data={"base_url": BASE, "session_token": "tok", "private_key": DeviceKey.generate().to_pem(), "member_id": "M-1"},
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _state(hass: HomeAssistant, platform: str, key: str):
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"M-1_{key}")
    assert entity_id, key
    return hass.states.get(entity_id)


async def test_daily_values_for_member_and_community(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(
        f"{BASE}/energy/daily?scope=eeg",
        json={"scope": "eeg", "unit": "kWh", "days": [_day("2026-11-27", True, 0.3125, 800.0)]},
    )
    aioclient_mock.get(
        f"{BASE}/energy/daily",
        json={"scope": "member", "unit": "kWh", "days": [
            _day("2026-11-26", True, 0.1),
            _day("2026-11-27", True, None, consumption=0.0),
            _day("2026-11-28", False, None),
        ]},
    )
    await _setup(hass, aioclient_mock)

    consumption = _state(hass, "sensor", "daily_consumption")
    assert consumption.state == "0.0"  # letzter vollständiger Tag, nicht der unvollständige
    assert consumption.attributes["date"] == "2026-11-27"
    assert consumption.attributes["unit_of_measurement"] == "kWh"
    assert "state_class" not in consumption.attributes
    # Ohne Verbrauch kein Anteil: unbekannt, nicht 0.
    assert _state(hass, "sensor", "daily_eeg_share").state == "unknown"
    assert _state(hass, "sensor", "eeg_daily_consumption").state == "800.0"
    assert _state(hass, "sensor", "eeg_daily_eeg_share").state == "31.25"

    calls = [str(c[1]) for c in aioclient_mock.mock_calls if "/energy/daily" in str(c[1])]
    assert len(calls) == 2 and any("scope=eeg" in c for c in calls)
    assert all("from=" in c and "to=" in c for c in calls)


async def test_no_daily_sensors_without_import(hass: HomeAssistant, aioclient_mock) -> None:
    await _setup(hass, aioclient_mock, {"import_energy": False})
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_daily_consumption") is None
    assert not [c for c in aioclient_mock.mock_calls if "/energy/daily" in str(c[1])]


async def test_surplus_forecast_sensors(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{BASE}/eeg/surplus-forecast", json=_forecast(), headers={"ETag": '"v1"'})
    entry = await _setup(hass, aioclient_mock, {"forecast": True})

    surplus = _state(hass, "sensor", "eeg_surplus")
    assert float(surplus.state) == 5.0  # laufende Viertelstunde
    assert surplus.attributes["method"] == "radiation"
    assert surplus.attributes["production_kw"] == 21.0
    assert len(surplus.attributes["forecast"]) == 4  # vergangene Viertelstunde fällt weg
    assert _state(hass, "binary_sensor", "eeg_surplus_now").state == "on"  # 5 ≥ 4
    window = _state(hass, "sensor", "next_surplus_window")
    assert window.attributes["expected_kw"] == 5.5  # 5 und 6, dann 2
    assert window.attributes["threshold_kw"] == 4.0

    # Unverändert: 304 mit dem gespeicherten ETag, die Werte bleiben.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/eeg/surplus-forecast", status=304)
    await entry.runtime_data.forecast.async_refresh()
    assert aioclient_mock.mock_calls[-1][3]["If-None-Match"] == '"v1"'
    assert entry.runtime_data.forecast.current()["surplusKw"] == 5.0

    # Nicht erreichbar: die letzte Vorschau bleibt bis zu ihrem Ende gültig.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/eeg/surplus-forecast", status=503, json={"reason": "billing_unavailable"})
    await entry.runtime_data.forecast.async_refresh()
    assert entry.runtime_data.forecast.valid()

    # Keine Vorschau (404): Sensoren nicht verfügbar.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/eeg/surplus-forecast", status=404, json={"reason": "no_forecast"})
    await entry.runtime_data.forecast.async_refresh()
    entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    assert _state(hass, "sensor", "eeg_surplus").state == "unavailable"
    assert _state(hass, "binary_sensor", "eeg_surplus_now").state == "unavailable"


async def test_threshold_and_negative_surplus(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{BASE}/eeg/surplus-forecast", json=_forecast(surpluses=(0.0, -3.0, 2.0, 9.0, 9.5)))
    await _setup(hass, aioclient_mock, {"forecast": True, "surplus_threshold_kw": 8.0})
    assert float(_state(hass, "sensor", "eeg_surplus").state) == -3.0
    assert _state(hass, "binary_sensor", "eeg_surplus_now").state == "off"
    window = _state(hass, "sensor", "next_surplus_window")
    assert window.attributes["expected_kw"] == 9.25
    assert window.attributes["threshold_kw"] == 8.0
    assert dt_util.parse_datetime(window.state) > dt_util.utcnow()


async def test_no_forecast_until_switched_on(hass: HomeAssistant, aioclient_mock) -> None:
    await _setup(hass, aioclient_mock)
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_eeg_surplus") is None
    assert not [c for c in aioclient_mock.mock_calls if "surplus-forecast" in str(c[1])]
    status = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/home-assistant/status")]
    assert status[-1][2]["forecast"] is False
