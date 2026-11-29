"""Ergebnis der Meldungen: Diagnose-Sensor und Meldung in Home Assistant."""

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import mock_new_endpoints
from custom_components.eeg_gruenlicht.api import DeviceKey
from custom_components.eeg_gruenlicht.const import DOMAIN

from .test_profile import CATALOG, MEMBER, _add_home

BASE = "https://api.eeg-gruenlicht.at/api"
PROFILE = "sensor.eeg_grunlicht_household_profile_result"
MEINE = "sensor.eeg_grunlicht_meine_angaben_result"
NOTIFY = "custom_components.eeg_gruenlicht.results.persistent_notification.async_create"


def _mock(aioclient_mock, *, profile_status=204, profile_json=None, meine=None) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.get(f"{BASE}/energy", json={"buckets": [], "coverage": {}})
    mock_new_endpoints(aioclient_mock)
    aioclient_mock.get(f"{BASE}/contract-catalog", json=CATALOG)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    aioclient_mock.put(f"{BASE}/home-profile", status=profile_status, json=profile_json)
    aioclient_mock.delete(f"{BASE}/home-profile", status=204)
    aioclient_mock.put(
        f"{BASE}/home-assistant/meine-angaben",
        json=meine or {"reported": 2, "rejected": [], "blocked": False, "unreachable": False},
    )
    aioclient_mock.delete(f"{BASE}/home-assistant/meine-angaben", status=204)


async def _setup(hass: HomeAssistant, options: dict) -> MockConfigEntry:
    _add_home(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="M-1",
        data={
            "base_url": BASE,
            "session_token": "tok",
            "private_key": DeviceKey.generate().to_pem(),
            "member_id": "M-1",
        },
        options={"import_energy": False, "devices": [], **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def test_not_enabled(hass: HomeAssistant, aioclient_mock) -> None:
    _mock(aioclient_mock)
    with patch(NOTIFY) as notify:
        await _setup(hass, {})
    assert hass.states.get(PROFILE).state == "not_enabled"
    assert hass.states.get(MEINE).state == "not_enabled"
    notify.assert_not_called()


async def test_proxy_account_rejected_once(hass: HomeAssistant, aioclient_mock) -> None:
    _mock(aioclient_mock, meine={"reported": 0, "rejected": [], "blocked": True, "unreachable": False})
    with patch(NOTIFY) as notify:
        entry = await _setup(hass, {"meine_angaben": True, "has_ev": True})
        state = hass.states.get(MEINE)
        assert state.state == "rejected"
        assert state.attributes["reason"] == "proxy"
        assert notify.call_count == 1
        assert "proxy accounts" in notify.call_args.args[1]

        # Der tägliche Abgleich mit gleichem Ergebnis bleibt still.
        await entry.runtime_data.meine_angaben.async_sync()
        assert notify.call_count == 1


async def test_accepted_then_partially(hass: HomeAssistant, aioclient_mock) -> None:
    _mock(aioclient_mock)
    with patch(NOTIFY) as notify:
        entry = await _setup(hass, {"meine_angaben": True, "pv_kwp": 9.8})
        assert hass.states.get(MEINE).state == "accepted"
        assert notify.call_count == 1

        _mock(aioclient_mock, meine={"reported": 1, "rejected": [{"field": "pv_kwp"}], "blocked": False})
        await entry.runtime_data.meine_angaben.async_sync()
        entry.runtime_data.async_update_listeners()
        await hass.async_block_till_done()
        state = hass.states.get(MEINE)
        assert state.state == "partially_accepted"
        assert state.attributes["rejected_fields"] == ["pv_kwp"]
        assert notify.call_count == 2
        assert "PV power" in notify.call_args.args[1]


async def test_profile_rejected_with_reason_and_failure_stays_silent(hass: HomeAssistant, aioclient_mock) -> None:
    _mock(aioclient_mock, profile_status=422, profile_json={"reason": "Testgrund"})
    with patch(NOTIFY) as notify:
        entry = await _setup(hass, {"report_profile": True, "profile_consent_at": "2026-11-28T00:00:00+00:00"})
        state = hass.states.get(PROFILE)
        assert state.state == "rejected"
        assert state.attributes["reason"] == "Testgrund"
        assert notify.call_count == 1
        assert "Testgrund" in notify.call_args.args[1]

        _mock(aioclient_mock, profile_status=503)
        reporter = entry.runtime_data.reporter
        try:
            await reporter.async_sync()
        except Exception:  # noqa: BLE001 - Verbindungsfehler wird nach oben gereicht
            pass
        assert reporter.result.status == "failed"
        assert notify.call_count == 1


async def test_withdrawal_is_reported(hass: HomeAssistant, aioclient_mock) -> None:
    _mock(aioclient_mock)
    with patch(NOTIFY) as notify:
        entry = await _setup(hass, {"report_profile": True, "profile_consent_at": "2026-11-28T00:00:00+00:00"})
        assert hass.states.get(PROFILE).state == "accepted"
        hass.config_entries.async_update_entry(entry, options={**entry.options, "report_profile": False})
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(PROFILE).state == "withdrawn"
    assert notify.call_count == 2
    assert "deleted your household profile" in notify.call_args.args[1]
