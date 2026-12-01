"""Freigabe „Live-Erzeugung teilen“: Dialog, Senden, Puffer, Ablehnungen, Ende der Freigabe."""

from datetime import datetime, timezone
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.eeg_gruenlicht.api import DeviceKey
from custom_components.eeg_gruenlicht.const import DOMAIN
from custom_components.eeg_gruenlicht.live import LiveGenerationReporter

from .conftest import mock_new_endpoints
from .test_profile import MEMBER, submit_summary

BASE = "https://api.eeg-gruenlicht.at/api"
LIVE = f"{BASE}/home-assistant/live-generation"
CONSENT = "2030-12-01T09:50:00+00:00"
OPTIONS = {
    "import_energy": False, "forecast": False,
    "live_generation": True, "live_power_sensor": "sensor.pv_power", "live_pv_kwp": 9.8,
    "live_consent": True, "live_consent_at": CONSENT,
}
MEANS = "custom_components.eeg_gruenlicht.live.LiveGenerationReporter.async_quarter_means"
NOTIFY = "custom_components.eeg_gruenlicht.results.persistent_notification.async_create"


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def quarters(*starts: str, values=(3.1, 3.2, 3.3)) -> dict:
    return {utc(s): list(values) for s in starts}


async def _setup(hass: HomeAssistant, aioclient_mock, options=None, live_json=None, live_status=200):
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    if live_json is not None or live_status != 200:
        aioclient_mock.put(LIVE, status=live_status, json=live_json)
    mock_new_endpoints(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="M-1",
        data={"base_url": BASE, "session_token": "tok", "private_key": DeviceKey.generate().to_pem(), "member_id": "M-1"},
        options=OPTIONS if options is None else options,
    )
    entry.add_to_hass(hass)
    with patch(MEANS, return_value={}):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _puts(aioclient_mock) -> list:
    return [c[2] for c in aioclient_mock.mock_calls if c[0] == "PUT" and str(c[1]) == LIVE]


def _live(entry) -> LiveGenerationReporter:
    return entry.runtime_data.live


async def test_sends_completed_quarters_after_consent_only(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, live_json={"accepted": 1, "rejected": []})
    means = quarters("2030-12-01T09:45:00", "2030-12-01T10:00:00")
    with patch(MEANS, return_value=means) as fetch, patch(NOTIFY) as notify:
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    # Einwilligung um 09:50: die Viertelstunde 09:45 wird nicht abgefragt, 10:15 ist noch nicht fertig.
    assert fetch.call_args.args == ("sensor.pv_power", utc("2030-12-01T10:00:00"), utc("2030-12-01T10:15:00"))
    assert _puts(aioclient_mock)[-1] == {
        "consentAt": "2030-12-01T09:50:00Z",
        "pvKwp": 9.8,
        "intervals": [{"start": "2030-12-01T10:00:00Z", "avgPowerKw": 3.2}],
    }
    assert _live(entry).result.status == "active"
    assert notify.call_count == 1

    # Nächster Lauf: nur die neue Viertelstunde.
    with patch(MEANS, return_value=quarters("2030-12-01T10:15:00", values=(-0.004, -0.002, -0.003))):
        await _live(entry).async_sync(now=utc("2030-12-01T10:33:00"))
    assert _puts(aioclient_mock)[-1]["intervals"] == [{"start": "2030-12-01T10:15:00Z", "avgPowerKw": 0.0}]


async def test_buffer_after_outage_and_rejected_intervals(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, live_status=503, live_json={"reason": "billing_unavailable"})
    with patch(MEANS, return_value=quarters("2030-12-01T10:00:00")), patch(NOTIFY) as notify:
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert _live(entry).result.status == "buffering"
    assert _live(entry).data.get("cursor") == "2030-12-01T10:00:00+00:00"  # ab hier nachreichen
    assert _live(entry).buffered_quarters(now=utc("2030-12-01T10:18:00")) == 1
    notify.assert_not_called()

    aioclient_mock.clear_requests()
    aioclient_mock.put(LIVE, json={"accepted": 1, "rejected": [{"start": "2030-12-01T10:15:00Z", "reason": "implausible"}]})
    with patch(MEANS, return_value=quarters("2030-12-01T10:00:00", "2030-12-01T10:15:00")):
        await _live(entry).async_sync(now=utc("2030-12-01T10:33:00"))
    assert [i["start"] for i in _puts(aioclient_mock)[-1]["intervals"]] == ["2030-12-01T10:00:00Z", "2030-12-01T10:15:00Z"]
    data = _live(entry).data
    assert (data["accepted_total"], data["rejected_total"], data["rejected_by_reason"]) == (1, 1, {"implausible": 1})

    # Abgelehnte Viertelstunden werden nicht erneut gesendet.
    with patch(MEANS, return_value=quarters("2030-12-01T10:00:00", "2030-12-01T10:15:00", "2030-12-01T10:30:00")):
        await _live(entry).async_sync(now=utc("2030-12-01T10:48:00"))
    assert [i["start"] for i in _puts(aioclient_mock)[-1]["intervals"]] == ["2030-12-01T10:30:00Z"]


async def test_incomplete_quarter_waits_then_is_skipped(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)
    partial = {utc("2030-12-01T10:00:00"): [3.0, 3.0]}
    with patch(MEANS, return_value=partial):
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert _puts(aioclient_mock) == []
    # Über eine Stunde später fehlt der Wert immer noch: überspringen, die folgenden senden.
    later = quarters(*[f"2030-12-01T{t}:00" for t in ("10:15", "10:30", "10:45", "11:00", "11:15")])
    with patch(MEANS, return_value={**partial, **later}):
        await _live(entry).async_sync(now=utc("2030-12-01T11:33:00"))
    assert [i["start"] for i in _puts(aioclient_mock)[-1]["intervals"]] == [
        "2030-12-01T10:15:00Z", "2030-12-01T10:30:00Z", "2030-12-01T10:45:00Z",
        "2030-12-01T11:00:00Z", "2030-12-01T11:15:00Z",
    ]


async def test_other_session_stops_until_new_consent(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, live_status=409, live_json={"reason": "other_session"})
    with patch(MEANS, return_value=quarters("2030-12-01T10:00:00")), patch(NOTIFY) as notify:
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
        assert _live(entry).result.status == "other_session"
        assert notify.call_count == 1
        await _live(entry).async_sync(now=utc("2030-12-01T10:33:00"))
    assert len(_puts(aioclient_mock)) == 1  # danach nichts mehr

    aioclient_mock.clear_requests()
    aioclient_mock.put(LIVE, json={"accepted": 1, "rejected": []})
    aioclient_mock.get(f"{BASE}/me", json=MEMBER)
    aioclient_mock.put(f"{BASE}/home-assistant/status", status=204)
    mock_new_endpoints(aioclient_mock)
    with patch(MEANS, return_value={}):
        hass.config_entries.async_update_entry(entry, options={**entry.options, "live_consent_at": "2030-12-01T10:40:00+00:00"})
        await hass.async_block_till_done(wait_background_tasks=True)
    with patch(MEANS, return_value=quarters("2030-12-01T10:45:00")):
        await _live(entry).async_sync(now=utc("2030-12-01T11:03:00"))
    assert [i["start"] for i in _puts(aioclient_mock)[-1]["intervals"]] == ["2030-12-01T10:45:00Z"]


async def test_too_large_is_split_and_422_is_rejection(hass: HomeAssistant, aioclient_mock) -> None:
    async def side_effect(method, url, data):
        if len(data["intervals"]) > 2:
            return AiohttpClientMockResponse(method, url, status=413, json={"reason": "body_too_large"})
        return AiohttpClientMockResponse(method, url, json={"accepted": len(data["intervals"]), "rejected": []})

    aioclient_mock.put(LIVE, side_effect=side_effect)
    entry = await _setup(hass, aioclient_mock)
    starts = [f"2030-12-01T10:{m:02d}:00" for m in (0, 15, 30, 45)] + ["2030-12-01T11:00:00"]
    with patch(MEANS, return_value=quarters(*starts)):
        await _live(entry).async_sync(now=utc("2030-12-01T11:18:00"))
    assert _live(entry).data["accepted_total"] == 5
    assert max(len(p["intervals"]) for p in _puts(aioclient_mock) if p) == 5  # erster Versuch
    assert _live(entry).result.status == "active"

    aioclient_mock.clear_requests()
    aioclient_mock.put(LIVE, status=422, json={"reason": "field:pvKwp"})
    with patch(MEANS, return_value=quarters("2030-12-01T11:15:00")), patch(NOTIFY) as notify:
        await _live(entry).async_sync(now=utc("2030-12-01T11:33:00"))
        await _live(entry).async_sync(now=utc("2030-12-01T11:48:00"))
    assert _live(entry).result.status == "rejected"
    assert _live(entry).result.reason == "field:pvKwp"
    assert len(_puts(aioclient_mock)) == 1
    assert notify.call_count == 1


async def test_buffer_is_limited_to_24_hours(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, options={**OPTIONS, "live_consent_at": "2030-11-28T00:00:00+00:00"})
    with patch(MEANS, return_value={}) as fetch:
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    assert fetch.call_args.args[1] == utc("2030-11-30T10:15:00")


async def test_dialog_consent_and_withdrawal(hass: HomeAssistant, aioclient_mock) -> None:
    fronius = MockConfigEntry(domain="fronius", title="Fronius")
    fronius.add_to_hass(hass)
    inverter = dr.async_get(hass).async_get_or_create(
        config_entry_id=fronius.entry_id, identifiers={("fronius", "inv")},
        manufacturer="Fronius", model="Primo GEN24 8.0", name="Wechselrichter",
    )
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create("sensor", "fronius", "grid", config_entry=fronius, device_id=inverter.id,
                                original_name="Grid power", original_device_class="power")
    pv = ent_reg.async_get_or_create("sensor", "fronius", "pv", config_entry=fronius, device_id=inverter.id,
                                     original_name="PV power", original_device_class="power")
    hass.states.async_set(pv.entity_id, "3200", {"unit_of_measurement": "W", "device_class": "power",
                                                 "state_class": "measurement", "friendly_name": "PV power"})
    hass.states.async_set("sensor.no_stats", "3.2", {"unit_of_measurement": "kW", "device_class": "power"})
    entry = await _setup(hass, aioclient_mock, options={"import_energy": False, "forecast": False})

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False, "live_generation": True},
    )
    assert result["step_id"] == "live_generation"
    sensor_key = next(k for k in result["data_schema"].schema if str(k) == "live_power_sensor")
    assert sensor_key.description == {"suggested_value": pv.entity_id}  # nicht die Netzleistung

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"live_power_sensor": "sensor.no_stats", "live_pv_kwp": 9.8, "live_consent": True}
    )
    assert result["errors"] == {"live_power_sensor": "no_statistics"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"live_power_sensor": pv.entity_id, "live_pv_kwp": 9.8, "live_consent": False}
    )
    assert result["errors"] == {"base": "consent_required"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"live_power_sensor": pv.entity_id, "live_pv_kwp": 9.8, "live_consent": True}
    )
    summary = result["description_placeholders"]["summary"]
    assert "**community forecast**" in summary
    assert "average power of “PV power”, plus 9.8 kWp" in summary
    with patch(MEANS, return_value={}):
        await submit_summary(hass, result)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["live_consent_at"]
    status = [c[2] for c in aioclient_mock.mock_calls if str(c[1]).endswith("/home-assistant/status")]
    assert status[-1]["liveGeneration"] is True

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"import_energy": False, "forecast": False, "report_profile": False, "meine_angaben": False, "live_generation": False},
    )
    assert "deletes the transmitted values" in result["description_placeholders"]["summary"]
    with patch(MEANS, return_value={}):
        await submit_summary(hass, result)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["live_consent_at"] is None
    assert [c for c in aioclient_mock.mock_calls if c[0] == "DELETE" and str(c[1]) == LIVE]
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_live_generation_result")
    assert hass.states.get(entity_id).state == "withdrawn"


async def test_waiting_until_the_first_quarter_is_sent(hass: HomeAssistant, aioclient_mock) -> None:
    hass.states.async_set("sensor.pv_power", "1200", {"unit_of_measurement": "W", "state_class": "measurement"})
    entry = await _setup(hass, aioclient_mock, live_json={"accepted": 1, "rejected": []})
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_live_generation_result")
    assert hass.states.get(entity_id).state == "waiting"
    with patch(MEANS, return_value=quarters("2030-12-01T10:00:00")), patch(NOTIFY):
        await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "active"


async def test_no_sync_while_home_assistant_starts(hass: HomeAssistant, aioclient_mock) -> None:
    from homeassistant.core import CoreState

    hass.states.async_set("sensor.pv_power", "1200", {"unit_of_measurement": "W", "state_class": "measurement"})
    entry = await _setup(hass, aioclient_mock, live_json={"accepted": 1, "rejected": []})
    hass.states.async_remove("sensor.pv_power")  # wie beim Start: Sensor noch nicht da
    hass.set_state(CoreState.starting)
    try:
        with patch(MEANS, return_value=quarters("2030-12-01T10:00:00")) as fetch, \
                patch("custom_components.eeg_gruenlicht.sharing._LOGGER.warning") as warning:
            await _live(entry).async_sync(now=utc("2030-12-01T10:18:00"))
    finally:
        hass.set_state(CoreState.running)
    fetch.assert_not_called()
    warning.assert_not_called()
    assert _puts(aioclient_mock) == []
