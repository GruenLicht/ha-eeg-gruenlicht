"""Geräteerkennung ab 0.5.0: Duplikate, Daikin, Hoymiles, ebusd, Zuordnung von Hand."""

import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eeg_gruenlicht.meine_angaben import build_fields
from custom_components.eeg_gruenlicht.profile import build_payload, detect_devices
from custom_components.eeg_gruenlicht.summary import build_summary

from .test_profile import _setup, submit_summary


def _entry(hass: HomeAssistant, domain: str) -> MockConfigEntry:
    entry = MockConfigEntry(domain=domain, title=domain)
    entry.add_to_hass(hass)
    return entry


def _dev(hass, entry, ident, manufacturer, model, name, serial=None):
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(entry.domain, ident)},
        manufacturer=manufacturer, model=model, name=name, serial_number=serial,
    )


def _capacity(hass, entry, device, wh: str) -> None:
    ent = er.async_get(hass).async_get_or_create(
        "sensor", entry.domain, f"{device.id}_cap", config_entry=entry, device_id=device.id,
        original_name="Maximale Kapazität",
    )
    hass.states.async_set(ent.entity_id, wh, {"unit_of_measurement": "Wh"})


def _fronius_twice(hass: HomeAssistant):
    """Dieselbe Anlage über Fronius und Fronius Modbus, ohne Seriennummern."""
    core, modbus = _entry(hass, "fronius"), _entry(hass, "fronius_modbus")
    ids = {}
    for entry in (core, modbus):
        _dev(hass, entry, "inv", "Fronius", "Primo GEN24 8.0 Plus", "Wechselrichter")
        _dev(hass, entry, "meter", "Fronius", "Smart Meter TS 65A-3", "Smart Meter")
        bat = _dev(hass, entry, "bat", "BYD", "Battery-Box Premium HVS", "Batterie")
        _capacity(hass, entry, bat, "10240.0")
        ids[entry.domain] = bat.id
    return ids


async def test_same_device_over_two_integrations_is_merged(hass: HomeAssistant) -> None:
    battery_ids = _fronius_twice(hass)
    found = detect_devices(hass)
    assert sorted(d.type for d in found) == ["battery", "inverter", "meter"]
    battery = next(d for d in found if d.type == "battery")
    assert set(battery.integrations) == {"fronius", "fronius_modbus"}
    assert battery.attributes == {"capacityKwh": 10.24}

    # Auch eine Auswahl aus 0.4.0, die nur den zweiten Eintrag enthält, zählt.
    options = {"devices": [battery_ids["fronius_modbus"]]}
    assert build_fields(hass, options) == {"battery_storage": True, "battery_kwh": 10.24}
    all_keys = {"devices": [k for d in found for k in d.keys]}
    assert build_fields(hass, all_keys)["battery_kwh"] == 10.24  # nur einmal gezählt
    assert len(build_payload(hass, all_keys)["devices"]) == 3


async def test_serial_number_decides_and_is_never_sent(hass: HomeAssistant) -> None:
    a, b = _entry(hass, "sma"), _entry(hass, "solarman")
    # Gleiche Seriennummer: zusammenführen, auch wenn das Modell anders heißt.
    _dev(hass, a, "inv", "SMA", "Sunny Tripower 10.0", "WR", serial="SN-TEST-0001")
    _dev(hass, b, "inv", "SMA", "STP 10.0-3AV-40", "WR", serial="sn-test-0001")
    # Gleiches Modell, verschiedene Seriennummern: zwei Geräte.
    _dev(hass, a, "inv2", "SMA", "Sunny Boy 3.0", "WR Garage", serial="SN-TEST-0002")
    _dev(hass, b, "inv2", "SMA", "Sunny Boy 3.0", "WR Carport", serial="SN-TEST-0003")
    found = [d for d in detect_devices(hass) if d.type == "inverter"]
    assert len(found) == 3

    payload = build_payload(hass, {"devices": [k for d in found for k in d.keys]})
    assert "sn-test" not in json.dumps(payload).lower()
    assert "serial" not in json.dumps(payload).lower()


async def test_identical_devices_of_one_integration_stay_separate(hass: HomeAssistant) -> None:
    dtu = _entry(hass, "opendtu")
    _dev(hass, dtu, "dtu", "OpenDTU", "OpenDTU", "OpenDTU-1A2B")
    _dev(hass, dtu, "w1", "Hoymiles", "HM-800", "Balkon links")
    _dev(hass, dtu, "w2", "Hoymiles", "HM-800", "Balkon rechts")
    found = detect_devices(hass)
    assert [d.model for d in found] == ["HM-800", "HM-800"]
    assert {d.type for d in found} == {"inverter"}


async def test_daikin_onecta_heat_pump_and_air_conditioner(hass: HomeAssistant) -> None:
    daikin = _entry(hass, "daikin_onecta")
    _dev(hass, daikin, "hp", "Daikin", "ELVH12S23EJ9W", "Altherma IndoorUnitHydro")
    split = _dev(hass, daikin, "ac", "Daikin", "dx4", "Wohnzimmer")
    found = {d.type: d for d in detect_devices(hass)}
    assert set(found) == {"heat_pump", "air_conditioner"}

    # Die Klimaanlage geht ins Haushaltsprofil, macht aber keine Wärmepumpe in „Meine Angaben“.
    only_split = {"devices": [split.id]}
    assert build_payload(hass, only_split)["devices"] == [
        {"type": "air_conditioner", "manufacturer": "Daikin", "model": "dx4",
         "integration": "daikin_onecta", "attributes": {}},
    ]
    assert build_fields(hass, only_split) == {}
    both = {"devices": [found["heat_pump"].key, split.id]}
    assert [d["type"] for d in build_payload(hass, both)["devices"]] == ["heat_pump", "air_conditioner"]


async def test_new_integrations(hass: HomeAssistant) -> None:
    for domain, model in (("ahoy_dtu", "HM-600"), ("hoymiles_wifi", "HMS-800W-2T")):
        entry = _entry(hass, domain)
        _dev(hass, entry, "dtu", "Hoymiles", "DTU-Lite-S", "DTU")
        _dev(hass, entry, "inv", "Hoymiles", model, "Balkon")
    mqtt = _entry(hass, "mqtt")
    _dev(hass, mqtt, "hm", "Hoymiles", "HMS-2000-4T", "Dach Ost")
    _dev(hass, mqtt, "hmu", "Vaillant", "HMU00", "ebusd hmu")
    _dev(hass, mqtt, "bai", "Vaillant", "BAI00", "ebusd bai")
    found = sorted((d.type, d.model) for d in detect_devices(hass))
    assert found == [
        ("heat_pump", "HMU00"),
        ("inverter", "HM-600"),
        ("inverter", "HMS-2000-4T"),
        ("inverter", "HMS-800W-2T"),
    ]


async def test_manual_assignment_in_dialog(hass: HomeAssistant, aioclient_mock) -> None:
    shelly = _entry(hass, "shelly")
    plug = _dev(hass, shelly, "plug", "Shelly", "Plus Plug S", "Steckdose Garage")
    entry = await _setup(hass, aioclient_mock)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"import_energy": True, "report_profile": True, "meine_angaben": False}
    )
    assert result["step_id"] == "devices"
    assert result["description_placeholders"]["count"] == "0"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"wallbox_kw": 11, "manual": {"wallbox": [plug.id]}}
    )
    for _ in ("supply", "feed_in", "notes"):
        result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert "Wallbox: Shelly Plus Plug S (11 kW)" in result["description_placeholders"]["summary"]
    await submit_summary(hass, result)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options["manual_devices"] == {"wallbox": [plug.id]}
    puts = [c for c in aioclient_mock.mock_calls if c[0] == "PUT" and str(c[1]).endswith("/home-profile")]
    assert puts[-1][2]["devices"] == [
        {"type": "wallbox", "manufacturer": "Shelly", "model": "Plus Plug S",
         "integration": "shelly", "attributes": {"chargingPowerKw": 11.0}},
    ]

    # Beim nächsten Öffnen steht die Zuordnung im (dann offenen) Abschnitt.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"import_energy": True, "report_profile": True, "meine_angaben": False}
    )
    manual = next(k for k in result["data_schema"].schema if str(k) == "manual")
    section = result["data_schema"].schema[manual]
    assert section.options["collapsed"] is False
    wallbox = next(k for k in section.schema.schema if str(k) == "wallbox")
    assert wallbox.description == {"suggested_value": [plug.id]}


async def test_mypyllant_stays_heat_pump(hass: HomeAssistant) -> None:
    entry = _entry(hass, "mypyllant")
    _dev(hass, entry, "sys", "Vaillant", "VWL 75/6", "Heizung")
    assert [d.type for d in detect_devices(hass)] == ["heat_pump"]


async def test_summary_in_german_with_missing_numbers(hass: HomeAssistant) -> None:
    hass.config.language = "de"
    daikin = _entry(hass, "daikin_onecta")
    _dev(hass, daikin, "hp", "Daikin", "ELVH12S23EJ9W", "Altherma IndoorUnitHydro")
    split = _dev(hass, daikin, "ac", "Daikin", "dx4", "Wohnzimmer")
    found = {d.type: d for d in detect_devices(hass)}
    options = {
        "meine_angaben": True, "report_profile": True, "import_energy": True,
        "devices": [found["heat_pump"].key, split.id], "pv_kwp": 9.8,
    }
    text = build_summary(hass, options, {})
    assert "**Meine Angaben**" in text
    assert "- PV-Anlage: ja, 9,8 kWp" in text
    assert "- Wärmepumpe: ja" in text
    assert "⚠ Wärmepumpe ohne Leistung: In „Meine Angaben“ steht nur „ja“." in text
    assert "**für die EEG-Verwaltung**" in text
    assert "  - Klimaanlage: Daikin dx4" in text
    assert "nicht übertragen" not in text
    assert "**nur Empfang**" in text
