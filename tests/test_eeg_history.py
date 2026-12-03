"""Verlauf der Tageswerte der ganzen EEG als Langzeitstatistik (Strang H-3).

Gegen eine Nachbildung von GET /energy/daily?scope=eeg. Der Name des Feldes mit der
Kennung der EEG ist in der Schnittstelle noch nicht festgelegt; die Tests setzen dafür
ein Testfeld ein.
"""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import list_statistic_ids, statistics_during_period
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.eeg_gruenlicht import eeg_history
from custom_components.eeg_gruenlicht.api import GruenLichtConnectionError, GruenLichtRejected
from custom_components.eeg_gruenlicht.eeg_history import EegHistory, day_start, statistic_id

TODAY = date(2030, 12, 1)
KEY_FIELD = "testEegKey"  # nur Test: Platzhalter für das Feld der Schnittstelle


@pytest.fixture(autouse=True)
def key_field_and_no_pause():
    with patch.object(eeg_history, "EEG_KEY_FIELD", KEY_FIELD), patch.object(eeg_history, "CHUNK_PAUSE", 0):
        yield


def _day(d: date, consumption: float = 1.0, complete: bool = True) -> dict:
    return {
        "date": d.isoformat(), "complete": complete,
        "consumptionKwh": consumption, "fromEegKwh": 0.25, "fromGridKwh": consumption - 0.25,
        "productionKwh": 0.5, "toEegKwh": 0.125, "toGridKwh": 0.0,
    }


def _response(start: date, end: date, key: str = "EEG-1", overrides: dict | None = None) -> dict:
    days, d = [], start
    while d <= end:
        days.append((overrides or {}).get(d) or _day(d))
        d += timedelta(days=1)
    return {"scope": "eeg", "unit": "kWh", KEY_FIELD: key, "days": days}


class FakeClient:
    """Nachbildung von energy_daily; zählt die Abfragen und kann Fehler werfen."""

    def __init__(self, key: str = "EEG-1", errors: dict | None = None, overrides: dict | None = None) -> None:
        self.key = key
        self.calls: list[tuple[str, str, str | None]] = []
        self.errors = errors or {}
        self.overrides = overrides or {}

    async def energy_daily(self, day_from: str, day_to: str, scope: str | None = None) -> dict:
        self.calls.append((day_from, day_to, scope))
        if (error := self.errors.pop(len(self.calls), None)) is not None:
            raise error
        return _response(date.fromisoformat(day_from), date.fromisoformat(day_to), self.key, self.overrides)


def _recent(key: str = "EEG-1", overrides: dict | None = None, today: date = TODAY) -> dict:
    """Antwort des regelmäßigen Abrufs: die letzten 30 Tage, heute noch nicht vollständig."""
    start = today - timedelta(days=29)
    response = _response(start, today, key, overrides)
    response["days"][-1]["complete"] = False
    return response


async def _rows(hass: HomeAssistant, key: str, metric: str = "consumption") -> list[dict]:
    await async_wait_recording_done(hass)
    sid = statistic_id(key, metric)
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2032, 1, 1, tzinfo=timezone.utc), {sid}, "hour", None, {"state", "sum"},
    )
    return stats.get(sid, [])


def _starts(rows: list[dict]) -> list[datetime]:
    return [datetime.fromtimestamp(r["start"], tz=timezone.utc) for r in rows]


async def test_without_eeg_key_nothing_happens(hass: HomeAssistant) -> None:
    client = FakeClient()
    history = EegHistory(hass, client, "e1")
    with patch.object(eeg_history, "EEG_KEY_FIELD", None):
        await history.async_run(_recent(), TODAY)
    assert client.calls == []
    assert await _rows(hass, "EEG-1") == []


async def test_backfill_twelve_months_in_chunks_then_refresh_without_extra_requests(hass: HomeAssistant) -> None:
    client = FakeClient()
    history = EegHistory(hass, client, "e1")
    with patch.object(eeg_history.asyncio, "sleep") as sleep:
        await history.async_run(_recent(), TODAY)
    # 365 Tage: 335 Tage nachholen in 6 Abschnitten (5 × 62 + 25), die letzten 30 aus dem Abruf.
    assert [(c[0], c[1]) for c in client.calls] == [
        ("2029-12-02", "2030-02-01"), ("2030-02-02", "2030-04-04"), ("2030-04-05", "2030-06-05"),
        ("2030-06-06", "2030-08-06"), ("2030-08-07", "2030-10-07"), ("2030-10-08", "2030-11-01"),
    ]
    assert {c[2] for c in client.calls} == {"eeg"}
    assert sleep.call_count == 5  # Pause zwischen den Abschnitten
    rows = await _rows(hass, "EEG-1")
    assert len(rows) == 364  # heute ist noch nicht vollständig
    assert rows[-1]["sum"] == pytest.approx(364.0)
    assert history.cursor == TODAY + timedelta(days=1)

    # Weitere Läufe nutzen nur noch den regelmäßigen Abruf: keine zusätzliche Abfrage.
    await history.async_run(_recent(today=TODAY + timedelta(days=1)), TODAY + timedelta(days=1))
    await history.async_run(_recent(today=TODAY + timedelta(days=2)), TODAY + timedelta(days=2))
    assert len(client.calls) == 6
    rows = await _rows(hass, "EEG-1")
    assert len(rows) == 366 and rows[-1]["sum"] == pytest.approx(366.0)


async def test_statistic_ids_contain_the_eeg_and_names(hass: HomeAssistant) -> None:
    history = EegHistory(hass, FakeClient(), "e1")
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        await history.async_run(_recent(), TODAY)
    await async_wait_recording_done(hass)
    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    ours = {i["statistic_id"]: i["name"] for i in ids if i["statistic_id"].startswith("eeg_gruenlicht:eeg_")}
    assert ours == {
        "eeg_gruenlicht:eeg_eeg_1_consumption": "EEG GrünLicht EEG gesamt: Verbrauch",
        "eeg_gruenlicht:eeg_eeg_1_from_eeg": "EEG GrünLicht EEG gesamt: Bezug aus der EEG",
        "eeg_gruenlicht:eeg_eeg_1_from_grid": "EEG GrünLicht EEG gesamt: Bezug aus dem Netz",
        "eeg_gruenlicht:eeg_eeg_1_production": "EEG GrünLicht EEG gesamt: Erzeugung",
        "eeg_gruenlicht:eeg_eeg_1_to_eeg": "EEG GrünLicht EEG gesamt: Einspeisung in die EEG",
        "eeg_gruenlicht:eeg_eeg_1_to_grid": "EEG GrünLicht EEG gesamt: Einspeisung ins Netz",
    }


async def test_corrected_and_late_day_in_the_middle_fix_all_later_sums(hass: HomeAssistant) -> None:
    history = EegHistory(hass, FakeClient(), "e1")
    late, corrected = TODAY - timedelta(days=20), TODAY - timedelta(days=10)
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        # Lauf 1: ein Tag in der Mitte noch unvollständig, ein anderer mit vorläufigem Wert.
        await history.async_run(_recent(overrides={late: _day(late, complete=False), corrected: _day(corrected, 5.0)}), TODAY)
        rows = await _rows(hass, "EEG-1")
        assert len(rows) == 28 and rows[-1]["sum"] == pytest.approx(27 * 1.0 + 5.0)
        # Lauf 2: der Tag kommt verspätet vollständig, der andere ist korrigiert.
        await history.async_run(_recent(overrides={late: _day(late, 3.0), corrected: _day(corrected, 2.0)}), TODAY)
    rows = await _rows(hass, "EEG-1")
    assert len(rows) == 29
    expected, total = [], 0.0
    for n in range(29, 0, -1):
        d = TODAY - timedelta(days=n)
        total += 3.0 if d == late else 2.0 if d == corrected else 1.0
        expected.append(total)
    assert [r["sum"] for r in rows] == pytest.approx(expected)
    assert _starts(rows)[9] == day_start(late)
    assert _starts(rows)[19] == day_start(corrected)


async def test_days_with_23_and_25_hours_start_at_vienna_midnight(hass: HomeAssistant) -> None:
    history = EegHistory(hass, FakeClient(), "e1")
    for today in (date(2030, 4, 2), date(2030, 10, 29)):
        with patch.object(eeg_history, "HISTORY_DAYS", 5):
            await history.async_run(_recent(today=today), today)
    starts = _starts(await _rows(hass, "EEG-1"))
    utc = timezone.utc
    assert datetime(2030, 3, 30, 23, tzinfo=utc) in starts  # 31.03. (23 Stunden) beginnt 00:00 MEZ
    assert datetime(2030, 3, 31, 22, tzinfo=utc) in starts  # 01.04. beginnt 00:00 MESZ
    assert datetime(2030, 10, 26, 22, tzinfo=utc) in starts  # 27.10. (25 Stunden) beginnt 00:00 MESZ
    assert datetime(2030, 10, 27, 23, tzinfo=utc) in starts  # 28.10. beginnt 00:00 MEZ


async def test_interrupted_backfill_resumes_after_restart(hass: HomeAssistant) -> None:
    client = FakeClient(errors={3: GruenLichtConnectionError("HTTP 429", retry_after=60)})
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent(), TODAY)
    assert len(client.calls) == 3
    assert history.cursor == date(2030, 4, 5)  # Abschnitt 3 nicht geholt: dort geht es weiter
    assert len(await _rows(hass, "EEG-1")) == 124  # 2 Abschnitte

    restarted = EegHistory(hass, client, "e1")  # Neustart von Home Assistant
    await restarted.async_load()
    await restarted.async_run(_recent(), TODAY)
    assert client.calls[3][0] == "2030-04-05"  # nicht von vorn
    assert len(client.calls) == 7
    rows = await _rows(hass, "EEG-1")
    assert len(rows) == 364 and rows[-1]["sum"] == pytest.approx(364.0)


async def test_range_the_api_does_not_deliver_is_skipped(hass: HomeAssistant) -> None:
    client = FakeClient(errors={1: GruenLichtRejected("out_of_range")})
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent(), TODAY)
    assert len(client.calls) == 6
    assert history.data["skipped_reason"] == "out_of_range"
    rows = await _rows(hass, "EEG-1")
    assert len(rows) == 364 - 62 and rows[-1]["sum"] == pytest.approx(302.0)


async def test_other_eeg_starts_a_new_series_and_same_eeg_continues(hass: HomeAssistant) -> None:
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        await EegHistory(hass, FakeClient(), "e1").async_run(_recent(), TODAY)
        # Neue Kopplung (neuer Eintrag) in derselben EEG: dieselbe Reihe, keine zweite.
        again = EegHistory(hass, FakeClient(), "e2")
        await again.async_run(_recent(today=TODAY + timedelta(days=1)), TODAY + timedelta(days=1))
        # Wechsel in eine andere EEG: neue Reihe ab 0, die alte bleibt unverändert.
        other = EegHistory(hass, FakeClient("EEG-2"), "e2")
        await other.async_load()
        await other.async_run(_recent("EEG-2", today=TODAY + timedelta(days=2)), TODAY + timedelta(days=2))
    first = await _rows(hass, "EEG-1")
    assert len(first) == 30 and first[-1]["sum"] == pytest.approx(30.0)
    second = await _rows(hass, "EEG-2")
    assert len(second) == 29 and second[0]["sum"] == pytest.approx(1.0)
    await async_wait_recording_done(hass)
    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    assert len([i for i in ids if i["statistic_id"].endswith("_consumption") and ":eeg_" in i["statistic_id"]]) == 2


async def test_answer_of_another_eeg_during_backfill_stops(hass: HomeAssistant) -> None:
    client = FakeClient("EEG-2")
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent("EEG-1"), TODAY)
    assert len(client.calls) == 1
    assert await _rows(hass, "EEG-2") == []


async def test_setup_backfills_and_diagnostics_show_state_without_key(hass: HomeAssistant, aioclient_mock) -> None:
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    from custom_components.eeg_gruenlicht.const import DOMAIN, TIMEZONE

    from custom_components.eeg_gruenlicht.diagnostics import async_get_config_entry_diagnostics

    from .test_receive import BASE, _setup

    today = dt_util.now(dt_util.get_time_zone(TIMEZONE)).date()  # Wiener Kalendertag, wie die Integration
    aioclient_mock.get(f"{BASE}/energy/daily?scope=eeg", json=_recent("EEG-TEST", today=today))
    entry = await _setup(hass, aioclient_mock)

    calls = [str(c[1]) for c in aioclient_mock.mock_calls if "scope=eeg" in str(c[1])]
    assert len(calls) == 7  # regelmäßiger Abruf + 6 Abschnitte beim ersten Lauf
    rows = await _rows(hass, "EEG-TEST")
    assert rows and datetime.fromtimestamp(rows[-1]["start"], tz=timezone.utc) == day_start(today - timedelta(days=1))

    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_eeg_daily_consumption")
    assert hass.states.get(sensor).attributes["statistic_id"] == "eeg_gruenlicht:eeg_eeg_test_consumption"
    share = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_eeg_daily_eeg_share")
    assert "statistic_id" not in hass.states.get(share).attributes
    member = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_daily_consumption")
    assert "statistic_id" not in hass.states.get(member).attributes

    diag = await async_get_config_entry_diagnostics(hass, entry)
    history = diag["received"]["eeg_history"]
    assert history["active"] is True and history["covered_until"] == (today + timedelta(days=1)).isoformat()
    assert "EEG-TEST" not in str(diag) and "eeg_test" not in str(diag)
