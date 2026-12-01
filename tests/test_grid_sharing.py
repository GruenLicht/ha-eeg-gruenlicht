"""Freigabe „Live-Netzbezug teilen“: Netz-Zähler aus dem Energie-Dashboard, Übertragung nach Vertrag, Dialog."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eeg_gruenlicht.api import DeviceKey, GruenLichtConflict, GruenLichtTooLarge
from custom_components.eeg_gruenlicht.const import DOMAIN
from custom_components.eeg_gruenlicht.grid import GridReporter, GridTransport, async_grid_meters

from .conftest import mock_new_endpoints
from .test_profile import MEMBER, submit_summary

BASE = "https://api.eeg-gruenlicht.at/api"
GRID = f"{BASE}/home-assistant/live-grid"
CONSENT = "2030-12-01T09:50:00+00:00"
OPTIONS = {
    "import_energy": False,
    "grid_sharing": True, "grid_import_sensor": ["sensor.bezug_ht", "sensor.bezug_nt"],
    "grid_export_sensor": ["sensor.einspeisung"], "grid_consent": True, "grid_consent_at": CONSENT,
}
ENERGY = "custom_components.eeg_gruenlicht.grid.GridReporter.async_quarter_energy"
MEANS = "custom_components.eeg_gruenlicht.sharing.QuarterSharingReporter.async_quarter_means"
NOTIFY = "custom_components.eeg_gruenlicht.results.persistent_notification.async_create"
METER = {"unit_of_measurement": "kWh", "state_class": "total_increasing", "device_class": "energy"}


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _meters(hass: HomeAssistant) -> None:
    for entity, name in (("sensor.bezug_ht", "Bezug HT"), ("sensor.bezug_nt", "Bezug NT"),
                         ("sensor.einspeisung", "Einspeisung")):
        hass.states.async_set(entity, "100", {**METER, "friendly_name": name})


async def _setup(hass: HomeAssistant, aioclient_mock, options=None, grid_status=None) -> MockConfigEntry:
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    if grid_status is not None:
        aioclient_mock.put(GRID, status=grid_status, json={"accepted": 1, "rejected": []} if grid_status == 200 else {})
    aioclient_mock.delete(GRID, status=204)
    mock_new_endpoints(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="M-1",
        data={"base_url": BASE, "session_token": "tok", "private_key": DeviceKey.generate().to_pem(), "member_id": "M-1"},
        options=OPTIONS if options is None else options,
    )
    entry.add_to_hass(hass)
    with patch(ENERGY, return_value={}), patch(MEANS, return_value={}):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _grid(entry) -> GridReporter:
    return entry.runtime_data.grid


def _calls(aioclient_mock, method: str, url: str) -> list:
    return [c[2] for c in aioclient_mock.mock_calls if c[0] == method and str(c[1]) == url]


class FakeTransport(GridTransport):
    """Antworten der API der Reihe nach, für 409, 413 und 422."""

    def __init__(self, responses) -> None:
        self.puts: list[list] = []
        self.deletes = 0
        self.responses = list(responses)

    async def put(self, client, consent_at, intervals):
        self.puts.append(intervals)
        response = self.responses.pop(0) if self.responses else {"accepted": len(intervals), "rejected": []}
        if isinstance(response, Exception):
            raise response
        return response

    async def delete(self, client):
        self.deletes += 1


async def test_contract_body_with_two_import_meters(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    entry = await _setup(hass, aioclient_mock, grid_status=200)
    # Je 5 Minuten in kWh; Hoch- und Niedertarif zählen zusammen.
    energy = {
        "sensor.bezug_ht": {utc("2030-12-01T10:00:00"): [0.1, 0.1, 0.1], utc("2030-12-01T10:15:00"): [0.1]},
        "sensor.bezug_nt": {utc("2030-12-01T10:00:00"): [0.0, 0.05, 0.05]},
        "sensor.einspeisung": {utc("2030-12-01T10:00:00"): [0.0, 0.0, 0.0001]},
    }
    with patch(ENERGY, side_effect=lambda entity, start, end: energy[entity]), patch(NOTIFY) as notify:
        await _grid(entry).async_sync(now=utc("2030-12-01T10:33:00"))
    assert _calls(aioclient_mock, "PUT", GRID) == [{
        "consentAt": "2030-12-01T09:50:00Z",
        "intervals": [{"start": "2030-12-01T10:00:00Z", "importKw": 1.6, "exportKw": 0.0}],
    }]
    assert _grid(entry).result.status == "active"
    assert "grid import" in notify.call_args.args[1]


async def test_without_export_meter_no_export_field(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    options = {**OPTIONS, "grid_import_sensor": "sensor.bezug_ht", "grid_export_sensor": []}  # Vorabversion: Text
    entry = await _setup(hass, aioclient_mock, options, grid_status=200)
    with patch(ENERGY, return_value={utc("2030-12-01T10:00:00"): [0.1, 0.1, 0.1]}):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert _calls(aioclient_mock, "PUT", GRID)[-1]["intervals"] == [{"start": "2030-12-01T10:00:00Z", "importKw": 1.2}]


async def test_quarter_waits_for_every_meter(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    entry = await _setup(hass, aioclient_mock, grid_status=200)
    energy = {
        "sensor.bezug_ht": {utc("2030-12-01T10:00:00"): [0.1, 0.1, 0.1]},
        "sensor.bezug_nt": {utc("2030-12-01T10:00:00"): [0.1, 0.1]},
        "sensor.einspeisung": {utc("2030-12-01T10:00:00"): [0.0, 0.0, 0.0]},
    }
    with patch(ENERGY, side_effect=lambda entity, start, end: energy[entity]):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert _calls(aioclient_mock, "PUT", GRID) == []


async def test_not_rolled_out_yet_keeps_values(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    entry = await _setup(hass, aioclient_mock, grid_status=404)
    full = {utc("2030-12-01T10:00:00"): [0.1, 0.1, 0.1]}
    with patch(ENERGY, return_value=full):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert _grid(entry).result.status == "buffering"
    assert _grid(entry).buffered_quarters(now=utc("2030-12-01T10:18:00")) == 1


async def test_other_session_too_large_rejected_and_withdrawal(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    entry = await _setup(hass, aioclient_mock)
    full = {utc(f"2030-12-01T10:{m:02d}:00"): [0.1, 0.1, 0.1] for m in (0, 15, 30, 45)}
    fake = FakeTransport([GruenLichtTooLarge("too_many_intervals"), {"accepted": 1, "rejected": []},
                          {"accepted": 1, "rejected": [{"start": "x", "reason": "implausible"}]},
                          GruenLichtConflict("other_session")])
    with patch.object(GridReporter, "transport", fake), patch(ENERGY, return_value=full), patch(NOTIFY):
        await _grid(entry).async_sync(now=utc("2030-12-01T10:48:00"))
        assert [len(p) for p in fake.puts] == [3, 1, 2]  # 413: geteilt
        assert _grid(entry).data["rejected_by_reason"] == {"implausible": 1}

        await _grid(entry).async_sync(now=utc("2030-12-01T11:03:00"))
        assert _grid(entry).result.status == "other_session"
        await _grid(entry).async_sync(now=utc("2030-12-01T11:18:00"))
        assert len(fake.puts) == 4  # danach nichts mehr

        hass.config_entries.async_update_entry(entry, options={**entry.options, "grid_sharing": False})
        await hass.async_block_till_done(wait_background_tasks=True)
        await _grid(entry).async_sync(now=utc("2030-12-01T11:33:00"))
    assert fake.deletes == 1
    assert _grid(entry).result.status == "withdrawn"


async def test_delete_and_status_field(hass: HomeAssistant, aioclient_mock) -> None:
    _meters(hass)
    entry = await _setup(hass, aioclient_mock)
    status = _calls(aioclient_mock, "PUT", f"{BASE}/home-assistant/status")
    assert status[-1]["liveGrid"] is True
    hass.config_entries.async_update_entry(entry, options={**entry.options, "grid_sharing": False})
    await hass.async_block_till_done(wait_background_tasks=True)
    await _grid(entry).async_sync(now=utc("2030-12-01T11:33:00"))
    assert len([c for c in aioclient_mock.mock_calls if c[0] == "DELETE" and str(c[1]) == GRID]) == 1


async def test_meters_from_both_energy_dashboard_formats(hass: HomeAssistant) -> None:
    _meters(hass)
    hass.states.async_set("sensor.netz_leistung", "500", {"unit_of_measurement": "W", "state_class": "measurement"})
    old = {"energy_sources": [{"type": "grid",
                               "flow_from": [{"stat_energy_from": "sensor.bezug_ht"}, {"stat_energy_from": "sensor.bezug_nt"}],
                               "flow_to": [{"stat_energy_to": "sensor.einspeisung"}],
                               "power": [{"stat_rate": "sensor.netz_leistung"}]}]}
    new = {"energy_sources": [{"type": "solar", "stat_energy_from": "sensor.pv"},
                              {"type": "grid", "stat_energy_from": "sensor.bezug_ht",
                               "stat_energy_to": "sensor.einspeisung",
                               "power_config": {"stat_rate": "sensor.netz_leistung"}}]}
    power_only = {"energy_sources": [{"type": "grid", "stat_energy_from": "sensor.netz_leistung"}]}
    for prefs, expected in ((old, (["sensor.bezug_ht", "sensor.bezug_nt"], ["sensor.einspeisung"])),
                            (new, (["sensor.bezug_ht"], ["sensor.einspeisung"])),
                            (power_only, ([], []))):
        async def manager(_hass, prefs=prefs):
            return SimpleNamespace(data=prefs)

        with patch("homeassistant.components.energy.data.async_get_manager", manager):
            assert await async_grid_meters(hass) == expected


async def _open_grid_step(hass: HomeAssistant, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
         "live_generation": False, "grid_sharing": True},
    )


async def test_dialog_without_grid_meters(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, {"import_energy": False})
    result = await _open_grid_step(hass, entry)
    assert result["step_id"] == "init"
    assert result["errors"] == {"base": "no_grid_meters"}


async def test_dialog_with_energy_dashboard_meters(hass: HomeAssistant, aioclient_mock) -> None:
    from homeassistant.components.energy.data import async_get_manager

    _meters(hass)
    manager = await async_get_manager(hass)
    await manager.async_update({"energy_sources": [{
        "type": "grid", "cost_adjustment_day": 0,
        "flow_from": [{"stat_energy_from": "sensor.bezug_ht", "stat_cost": None,
                       "entity_energy_price": None, "number_energy_price": None}],
        "flow_to": [{"stat_energy_to": "sensor.einspeisung", "stat_compensation": None,
                     "entity_energy_price": None, "number_energy_price": None}],
    }]})
    entry = await _setup(hass, aioclient_mock, {"import_energy": False})
    result = await _open_grid_step(hass, entry)
    assert result["step_id"] == "grid_sharing"
    assert [str(k) for k in result["data_schema"].schema] == ["grid_consent"]
    assert result["description_placeholders"] == {"imports": "“Bezug HT”", "exports": "“Einspeisung”"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"grid_consent": False})
    assert result["errors"] == {"base": "consent_required"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"grid_consent": True})
    summary = result["description_placeholders"]["summary"]
    assert ("Live grid import: per quarter hour the grid import from “Bezug HT” and the grid export from "
            "“Einspeisung” in kW, separately and not netted") in summary
    with patch(ENERGY, return_value={}):
        await submit_summary(hass, result)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["grid_import_sensor"] == ["sensor.bezug_ht"]
    assert entry.options["grid_export_sensor"] == ["sensor.einspeisung"]
    assert entry.options["grid_consent_at"]
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_grid_sharing_result")
    assert hass.states.get(entity_id).state == "waiting"


async def test_hidden_without_transport(hass: HomeAssistant, aioclient_mock) -> None:
    """Ohne Übertragung kein Schalter; eine gespeicherte Einwilligung endet beim Speichern."""
    from custom_components.eeg_gruenlicht.grid import TRANSPORT

    _meters(hass)
    entry = await _setup(hass, aioclient_mock)
    with patch.object(TRANSPORT, "ready", False):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert "grid_sharing" not in {str(k) for k in result["data_schema"].schema}
        assert result["description_placeholders"]["grid"] == ""
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False,
             "live_generation": False},
        )
        assert "The consent “Share live grid import” ends." in result["description_placeholders"]["summary"]
        with patch(ENERGY, return_value={}):
            await submit_summary(hass, result)
            await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["grid_sharing"] is False
    assert entry.options["grid_consent_at"] is None


async def test_diagnostics_show_grid_without_sensor_ids(hass: HomeAssistant, aioclient_mock) -> None:
    from custom_components.eeg_gruenlicht.diagnostics import async_get_config_entry_diagnostics

    _meters(hass)
    entry = await _setup(hass, aioclient_mock)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["consents"]["grid_sharing"] is True
    assert diag["settings"]["grid_meter_units"] == {"import": ["kWh", "kWh"], "export": ["kWh"]}
    assert diag["results"]["grid_sharing"]["accepted_total"] == 0
    assert "sensor.bezug" not in str(diag)
