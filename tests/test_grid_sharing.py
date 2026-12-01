"""Freigabe „Live-Netzbezug teilen“: Dialog, Werte aus Leistung oder Energie, Übertragung über GridTransport.

Der Vertrag der GrünLicht-API für den Netzbezug steht noch aus. Die Tests
setzen deshalb eine nachgebildete Übertragung ein; sie prüfen alles bis zur
Übergabe an GridTransport und den Umgang mit dessen Antworten.
"""

from datetime import datetime, timezone
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eeg_gruenlicht.api import DeviceKey, GruenLichtConflict, GruenLichtTooLarge
from custom_components.eeg_gruenlicht.const import DOMAIN
from custom_components.eeg_gruenlicht.grid import TRANSPORT, GridReporter, GridTransport

from .conftest import mock_new_endpoints
from .test_profile import MEMBER, submit_summary

BASE = "https://api.eeg-gruenlicht.at/api"
CONSENT = "2030-12-01T09:50:00+00:00"
OPTIONS = {
    "import_energy": False,
    "grid_sharing": True, "grid_import_sensor": "sensor.grid_import_power",
    "grid_export_sensor": "sensor.grid_export_power", "grid_consent": True, "grid_consent_at": CONSENT,
}
MEANS = "custom_components.eeg_gruenlicht.grid.GridReporter.async_quarter_means"
ENERGY = "custom_components.eeg_gruenlicht.grid.GridReporter.async_quarter_energy"
NOTIFY = "custom_components.eeg_gruenlicht.results.persistent_notification.async_create"


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class FakeTransport(GridTransport):
    """Nachbildung nach dem Muster der Live-Erzeugung, bis der Vertrag vorliegt."""

    ready = True

    def __init__(self, responses=None) -> None:
        self.puts: list[tuple[str, list]] = []
        self.deletes = 0
        self.responses = list(responses or [])

    async def put(self, client, consent_at, intervals):
        self.puts.append((consent_at, intervals))
        response = self.responses.pop(0) if self.responses else {"accepted": len(intervals), "rejected": []}
        if isinstance(response, Exception):
            raise response
        return response

    async def delete(self, client):
        self.deletes += 1


def _states(hass: HomeAssistant, unit: str = "W", state_class: str = "measurement") -> None:
    for name in ("import", "export"):
        hass.states.async_set(
            f"sensor.grid_{name}_power", "500",
            {"unit_of_measurement": unit, "state_class": state_class, "friendly_name": f"Netz {name}"},
        )


async def _setup(hass: HomeAssistant, aioclient_mock, options=None) -> MockConfigEntry:
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    mock_new_endpoints(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="M-1",
        data={"base_url": BASE, "session_token": "tok", "private_key": DeviceKey.generate().to_pem(), "member_id": "M-1"},
        options=OPTIONS if options is None else options,
    )
    entry.add_to_hass(hass)
    with patch(MEANS, return_value={}), patch(ENERGY, return_value={}):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _grid(entry) -> GridReporter:
    return entry.runtime_data.grid


async def test_nothing_is_sent_until_the_contract_is_filled(hass: HomeAssistant, aioclient_mock) -> None:
    assert TRANSPORT.ready is False and TRANSPORT.status_field is None
    _states(hass)
    entry = await _setup(hass, aioclient_mock)
    with patch(MEANS, return_value={utc("2030-12-01T10:00:00"): [1.0, 1.0, 1.0]}) as fetch:
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    fetch.assert_not_called()
    status = [c[2] for c in aioclient_mock.mock_calls if str(c[1]).endswith("/home-assistant/status")]
    assert set(status[-1]) == {"pluginVersion", "importEnergy", "reportProfile", "meineAngaben",
                               "liveGeneration", "forecast", "controllable"}


async def test_power_sensors_import_and_export(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    entry = await _setup(hass, aioclient_mock)
    fake = FakeTransport()
    means = {
        "sensor.grid_import_power": {utc("2030-12-01T10:00:00"): [1.2, 1.3, 1.4]},
        "sensor.grid_export_power": {utc("2030-12-01T10:00:00"): [0.0, -0.001, 0.003]},
    }
    with patch.object(GridReporter, "transport", fake), \
            patch(MEANS, side_effect=lambda entity, start, end: means[entity]), patch(NOTIFY) as notify:
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert fake.puts == [("2030-12-01T09:50:00Z", [
        {"start": "2030-12-01T10:00:00Z", "import_kw": 1.3, "export_kw": 0.001},
    ])]
    assert _grid(entry).result.status == "active"
    assert "grid import" in notify.call_args.args[1]


async def test_energy_meter_without_export(hass: HomeAssistant, aioclient_mock) -> None:
    hass.states.async_set("sensor.grid_import_energy", "1234.5",
                          {"unit_of_measurement": "kWh", "state_class": "total_increasing"})
    options = {**OPTIONS, "grid_import_sensor": "sensor.grid_import_energy", "grid_export_sensor": None}
    entry = await _setup(hass, aioclient_mock, options)
    fake = FakeTransport()
    # Je 5 Minuten 0,1 kWh = 0,3 kWh in der Viertelstunde = 1,2 kW im Mittel.
    energy = {utc("2030-12-01T10:00:00"): [0.1, 0.1, 0.1], utc("2030-12-01T10:15:00"): [0.1, 0.1]}
    with patch.object(GridReporter, "transport", fake), patch(ENERGY, return_value=energy):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:33:00"))
    assert fake.puts[-1][1] == [{"start": "2030-12-01T10:00:00Z", "import_kw": 1.2}]  # 10:15 noch unvollständig


async def test_incomplete_export_holds_back_the_quarter(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    entry = await _setup(hass, aioclient_mock)
    fake = FakeTransport()
    means = {
        "sensor.grid_import_power": {utc("2030-12-01T10:00:00"): [1.0, 1.0, 1.0]},
        "sensor.grid_export_power": {utc("2030-12-01T10:00:00"): [0.0, 0.0]},
    }
    with patch.object(GridReporter, "transport", fake), \
            patch(MEANS, side_effect=lambda entity, start, end: means[entity]):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert fake.puts == []


async def test_other_session_too_large_and_withdrawal(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    entry = await _setup(hass, aioclient_mock)
    full = {utc(f"2030-12-01T10:{m:02d}:00"): [1.0, 1.0, 1.0] for m in (0, 15, 30, 45)}
    fake = FakeTransport([GruenLichtTooLarge("too_many_intervals"), {"accepted": 1, "rejected": []},
                          {"accepted": 1, "rejected": [{"start": "x", "reason": "implausible"}]},
                          GruenLichtConflict("other_session")])
    with patch.object(GridReporter, "transport", fake), patch(MEANS, return_value=full), patch(NOTIFY):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:48:00"))
        data = _grid(entry).data
        assert [len(p[1]) for p in fake.puts] == [3, 1, 2]  # 413: geteilt
        assert data["rejected_by_reason"] == {"implausible": 1}

        await _grid(entry).async_sync(now=utc("2030-12-01T11:03:00"))
        assert _grid(entry).result.status == "other_session"
        await _grid(entry).async_sync(now=utc("2030-12-01T11:18:00"))
        assert len(fake.puts) == 4  # danach nichts mehr

        hass.config_entries.async_update_entry(entry, options={**entry.options, "grid_sharing": False})
        await hass.async_block_till_done(wait_background_tasks=True)
        await _grid(entry).async_sync(now=utc("2030-12-01T11:33:00"))
    assert fake.deletes == 1
    assert _grid(entry).result.status == "withdrawn"


async def test_status_field_comes_from_the_contract(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    with patch.object(TRANSPORT, "status_field", "liveGridField"):
        await _setup(hass, aioclient_mock)
    status = [c[2] for c in aioclient_mock.mock_calls if str(c[1]).endswith("/home-assistant/status")]
    assert status[-1]["liveGridField"] is True


async def test_dialog_suggests_energy_dashboard_sensors(hass: HomeAssistant, aioclient_mock) -> None:
    from homeassistant.components.energy.data import async_get_manager

    hass.states.async_set("sensor.zaehler_bezug", "100", {"unit_of_measurement": "kWh", "state_class": "total_increasing",
                                                         "friendly_name": "Zähler Bezug"})
    hass.states.async_set("sensor.zaehler_einspeisung", "50", {"unit_of_measurement": "kWh",
                                                                "state_class": "total_increasing"})
    hass.states.async_set("sensor.hausverbrauch", "800", {"unit_of_measurement": "W"})
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": [{
        "type": "grid", "cost_adjustment_day": 0,
        "flow_from": [{"stat_energy_from": "sensor.zaehler_bezug", "stat_cost": None,
                       "entity_energy_price": None, "number_energy_price": None}],
        "flow_to": [{"stat_energy_to": "sensor.zaehler_einspeisung", "stat_compensation": None,
                     "entity_energy_price": None, "number_energy_price": None}],
    }]})
    entry = await _setup(hass, aioclient_mock, {"import_energy": False})
    ready = patch.object(TRANSPORT, "ready", True)
    ready.start()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
         "live_generation": False, "grid_sharing": True},
    )
    assert result["step_id"] == "grid_sharing"
    keys = {str(k): k for k in result["data_schema"].schema}
    assert keys["grid_import_sensor"].description == {"suggested_value": "sensor.zaehler_bezug"}
    assert keys["grid_export_sensor"].description == {"suggested_value": "sensor.zaehler_einspeisung"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid_import_sensor": "sensor.hausverbrauch", "grid_consent": True}
    )
    assert result["errors"] == {"grid_import_sensor": "no_statistics"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid_import_sensor": "sensor.zaehler_bezug",
                            "grid_export_sensor": "sensor.zaehler_bezug", "grid_consent": True}
    )
    assert result["errors"] == {"grid_export_sensor": "same_sensor"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid_import_sensor": "sensor.zaehler_bezug", "grid_consent": False}
    )
    assert result["errors"] == {"base": "consent_required"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid_import_sensor": "sensor.zaehler_bezug",
                            "grid_export_sensor": "sensor.zaehler_einspeisung", "grid_consent": True}
    )
    summary = result["description_placeholders"]["summary"]
    assert "Live grid import: per quarter hour the average grid import of “Zähler Bezug” and the grid export of" in summary
    assert "Live generation: off" in summary
    with patch(MEANS, return_value={}), patch(ENERGY, return_value={}):
        await submit_summary(hass, result)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["grid_consent_at"]
    assert entry.options["grid_import_sensor"] == "sensor.zaehler_bezug"
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_grid_sharing_result")
    assert hass.states.get(entity_id).state == "waiting"  # eingewilligt, noch keine Viertelstunde gesendet
    ready.stop()


async def test_diagnostics_show_grid_without_sensor_ids(hass: HomeAssistant, aioclient_mock) -> None:
    from custom_components.eeg_gruenlicht.diagnostics import async_get_config_entry_diagnostics

    _states(hass, unit="kW")
    entry = await _setup(hass, aioclient_mock)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["consents"]["grid_sharing"] is True
    assert diag["settings"]["grid_sensor_units"] == {"import": "kW", "export": "kW"}
    assert diag["results"]["grid_sharing"]["accepted_total"] == 0
    assert "sensor.grid_import_power" not in str(diag)


async def test_suggestion_from_grid_connection_format(hass: HomeAssistant) -> None:
    """Ab Home Assistant 2026.11 stehen Bezug und Einspeisung direkt an der Netzquelle."""
    from types import SimpleNamespace

    from custom_components.eeg_gruenlicht.grid import async_suggest_grid_sensors

    hass.states.async_set("sensor.bezug", "1", {"unit_of_measurement": "kWh", "state_class": "total_increasing"})
    hass.states.async_set("sensor.einspeisung", "1", {"unit_of_measurement": "kWh", "state_class": "total_increasing"})
    prefs = {"energy_sources": [{"type": "solar", "stat_energy_from": "sensor.pv"}, {
        "type": "grid", "stat_energy_from": "sensor.bezug", "stat_energy_to": "sensor.einspeisung",
        "cost_adjustment_day": 0,
    }]}

    async def manager(_hass):
        return SimpleNamespace(data=prefs)

    with patch("homeassistant.components.energy.data.async_get_manager", manager):
        assert await async_suggest_grid_sensors(hass) == ("sensor.bezug", "sensor.einspeisung", False)
        prefs["energy_sources"][1]["power_config"] = {"stat_rate_from": "sensor.grid_import_power",
                                                      "stat_rate_to": "sensor.grid_export_power"}
        _states(hass)
        assert await async_suggest_grid_sensors(hass) == ("sensor.grid_import_power", "sensor.grid_export_power", False)
        # Nur ein Leistungssensor mit Vorzeichen und keine Zähler: dieser, als Sensor für beide Richtungen
        prefs["energy_sources"][1] = {"type": "grid", "power_config": {"stat_rate": "sensor.grid_import_power"}}
        assert await async_suggest_grid_sensors(hass) == ("sensor.grid_import_power", None, True)


async def test_dialog_keeps_choice_after_error(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    entry = await _setup(hass, aioclient_mock, {"import_energy": False})
    with patch.object(TRANSPORT, "ready", True):
        result = await _grid_step_errors(hass, entry)
    keys = {str(k): k for k in result["data_schema"].schema}
    assert keys["grid_import_sensor"].description == {"suggested_value": "sensor.grid_import_power"}
    assert keys["grid_export_sensor"].description == {"suggested_value": "sensor.grid_export_power"}


async def _grid_step_errors(hass: HomeAssistant, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
         "live_generation": False, "grid_sharing": True},
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid_import_sensor": "sensor.grid_import_power",
                            "grid_export_sensor": "sensor.grid_export_power", "grid_consent": False}
    )
    assert result["errors"] == {"base": "consent_required"}
    return result


async def test_hidden_until_the_contract_is_filled(hass: HomeAssistant, aioclient_mock) -> None:
    """Ohne Übertragung kein Schalter und kein Absatz; eine gespeicherte Einwilligung endet beim Speichern."""
    _states(hass)
    entry = await _setup(hass, aioclient_mock)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "grid_sharing" not in {str(k) for k in result["data_schema"].schema}
    assert result["description_placeholders"]["grid"] == ""
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
         "live_generation": False},
    )
    assert "The consent “Share live grid import” ends." in result["description_placeholders"]["summary"]
    with patch(MEANS, return_value={}), patch(ENERGY, return_value={}):
        await submit_summary(hass, result)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["grid_sharing"] is False
    assert entry.options["grid_consent_at"] is None

    with patch.object(TRANSPORT, "ready", True):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "grid_sharing" in {str(k) for k in result["data_schema"].schema}
    assert "Share live grid import" in result["description_placeholders"]["grid"]


async def test_one_sensor_for_both_directions(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    options = {**OPTIONS, "grid_export_sensor": None, "grid_signed": True}
    entry = await _setup(hass, aioclient_mock, options)
    fake = FakeTransport()
    # 5-Minuten-Mittelwerte: 1,2 kW Bezug, dann zweimal 0,6 kW Einspeisung
    means = {utc("2030-12-01T10:00:00"): [1.2, -0.6, -0.6]}
    with patch.object(GridReporter, "transport", fake), patch(MEANS, return_value=means):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert fake.puts[-1][1] == [{"start": "2030-12-01T10:00:00Z", "import_kw": 0.4, "export_kw": 0.4}]


async def test_one_sensor_dialog_checks(hass: HomeAssistant, aioclient_mock) -> None:
    _states(hass)
    hass.states.async_set("sensor.zaehler", "1", {"unit_of_measurement": "kWh", "state_class": "total_increasing"})
    entry = await _setup(hass, aioclient_mock, {"import_energy": False})
    with patch.object(TRANSPORT, "ready", True):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
             "live_generation": False, "grid_sharing": True},
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"grid_import_sensor": "sensor.zaehler", "grid_signed": True, "grid_consent": True}
        )
        assert result["errors"] == {"grid_import_sensor": "signed_needs_power"}
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"grid_import_sensor": "sensor.grid_import_power", "grid_signed": True,
                                "grid_export_sensor": "sensor.grid_export_power", "grid_consent": True}
        )
        assert result["errors"] == {"grid_export_sensor": "signed_with_export"}
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"grid_import_sensor": "sensor.grid_import_power", "grid_signed": True,
                                "grid_consent": True}
        )
        assert "the grid export from the negative values of the same sensor" in \
            result["description_placeholders"]["summary"]
