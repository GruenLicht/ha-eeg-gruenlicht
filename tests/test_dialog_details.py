"""Freitext bei „anderer Tarif“, erweiterter Zweck, „wird nachgereicht“, Hinweis bei neuem Datensatz, Diagnose."""

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eeg_gruenlicht.api import DeviceKey
from custom_components.eeg_gruenlicht.const import DOMAIN
from custom_components.eeg_gruenlicht.diagnostics import async_get_config_entry_diagnostics

from .conftest import mock_new_endpoints
from .test_profile import MEMBER, _add_home, submit_summary

BASE = "https://api.eeg-gruenlicht.at/api"
NOTIFY = "custom_components.eeg_gruenlicht.results.persistent_notification.async_create"
CATALOG = {
    "suppliers": [
        {"id": "s1", "name": "Wien Energie", "products": [
            {"id": "p1", "name": "Optima Garant", "tariffType": "fixed"},
            {"id": "other", "name": "anderer Tarif", "freeText": True},
        ]},
    ],
    "feedInBuyers": [
        {"id": "b1", "name": "OeMAG", "products": [
            {"id": "m1", "name": "Marktpreis", "tariffType": "indexed"},
            {"id": "other", "name": "anderer Tarif", "freeText": True},
        ]},
    ],
}


async def _setup(hass: HomeAssistant, aioclient_mock, options: dict, meine=None) -> MockConfigEntry:
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.get(f"{BASE}/energy", json={"buckets": [], "coverage": {}})
    aioclient_mock.get(f"{BASE}/contract-catalog", json=CATALOG)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    aioclient_mock.put(f"{BASE}/home-profile", status=204)
    aioclient_mock.put(f"{BASE}/home-assistant/meine-angaben",
                       json=meine or {"reported": 1, "rejected": [], "blocked": False, "unreachable": False})
    mock_new_endpoints(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="M-1",
        data={"base_url": BASE, "session_token": "tok", "private_key": DeviceKey.generate().to_pem(), "member_id": "M-1"},
        options={"import_energy": False, "forecast": False, **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _profiles(aioclient_mock) -> list:
    return [c[2] for c in aioclient_mock.mock_calls if c[0] == "PUT" and str(c[1]).endswith("/home-profile")]


async def _to_supply(hass, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": True, "meine_angaben": False, "live_generation": False},
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["step_id"] == "supply"
    return result


async def test_other_tariff_is_asked_as_free_text(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, {})
    result = await _to_supply(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"supplier": "Wien Energie", "supply_tariff_type": "dynamic"}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"supply_product": "anderer Tarif"})
    assert result["step_id"] == "supply_product_text"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"supply_product": " Spezialtarif "})
    assert result["step_id"] == "feed_in"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"feed_in_buyer": "OeMAG", "feed_in_tariff_type": "unknown"}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"feed_in_product": "anderer Tarif"})
    assert result["step_id"] == "feed_in_product_text"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"feed_in_product": "Sondervertrag"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    await submit_summary(hass, result)
    await hass.async_block_till_done(wait_background_tasks=True)

    body = _profiles(aioclient_mock)[-1]
    assert body["supply"] == {"company": "Wien Energie", "product": "Spezialtarif", "tariffType": "dynamic"}
    assert body["feedIn"] == {"company": "OeMAG", "product": "Sondervertrag", "tariffType": "unknown"}


async def test_extended_purpose_needs_new_confirmation(hass: HomeAssistant, aioclient_mock) -> None:
    old = "2026-10-01T08:00:00+00:00"
    entry = await _setup(hass, aioclient_mock, {"report_profile": True, "profile_consent_at": old})
    # Einwilligung aus 0.4.0: gemeldet wird der Zweck, in den eingewilligt wurde.
    assert _profiles(aioclient_mock)[-1]["purpose"] == "individuellere Angebote der EEG"
    assert _profiles(aioclient_mock)[-1]["consentAt"] == old

    result = await _to_supply(hass, entry)
    for _ in ("supply", "feed_in", "notes"):
        result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert "purpose of the household profile has been extended" in result["description_placeholders"]["summary"]
    await submit_summary(hass, result)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["profile_consent_at"] != old
    assert _profiles(aioclient_mock)[-1]["purpose"] == "individuellere Angebote der EEG und die Gestaltung der EEG-Tarife"


async def test_unreachable_billing_is_pending_and_retried_soon(hass: HomeAssistant, aioclient_mock) -> None:
    with patch(NOTIFY) as notify:
        entry = await _setup(hass, aioclient_mock, {"meine_angaben": True, "has_ev": True},
                             meine={"reported": 0, "rejected": [], "blocked": False, "unreachable": True})
    reporter = entry.runtime_data.meine_angaben
    assert reporter.result.status == "pending"
    assert reporter.retry_in == 3600
    notify.assert_not_called()
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_meine_angaben_result")
    assert hass.states.get(entity_id).state == "pending"


def test_wrong_member_explains_new_setup() -> None:
    folder = Path(__file__).parent.parent / "custom_components" / "eeg_gruenlicht" / "translations"
    de = json.loads((folder / "de.json").read_text(encoding="utf-8"))
    text = de["config"]["abort"]["wrong_member"]
    assert "Entfernen Sie diese Integration" in text and "neuen Kurzcode" in text


async def test_diagnostics_without_names_serials_or_member_data(hass: HomeAssistant, aioclient_mock) -> None:
    _add_home(hass)
    shelly = MockConfigEntry(domain="shelly", title="Shelly")
    shelly.add_to_hass(hass)
    plug = dr.async_get(hass).async_get_or_create(
        config_entry_id=shelly.entry_id, identifiers={("shelly", "plug")}, manufacturer="Shelly",
        model="Pro 3EM", name="Zähler Keller", serial_number="SN-TEST-9",
    )
    er.async_get(hass).async_get_or_create("sensor", "shelly", "p", config_entry=shelly, device_id=plug.id,
                                           original_device_class="power")
    entry = await _setup(hass, aioclient_mock, {"report_profile": True, "profile_consent_at": "2026-11-01T00:00:00+00:00"})

    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag, ensure_ascii=False)
    for forbidden in ("PV-Dach", "Zähler Keller", "SN-TEST", "Test", "M-1", "tok", "PRIVATE", "AT00"):
        assert forbidden not in text, forbidden
    assert {d["type"] for d in diag["detected_devices"]} == {"inverter", "battery", "meter", "heat_pump"}
    assert {"integration": "shelly", "manufacturer": "Shelly", "model": "Pro 3EM",
            "reason": "no_rule_for_integration", "sensor_classes": ["power"]} in diag["not_detected_devices"]
    assert diag["consents"]["report_profile"] is True
    assert diag["results"]["household_profile"]["status"] == "accepted"
