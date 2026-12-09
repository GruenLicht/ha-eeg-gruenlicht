"""Verlauf der Tageswerte der ganzen EEG als Langzeitstatistik (Strang H-3).

Gegen eine Nachbildung von GET /energy/daily?scope=eeg mit dem Feld eegKey
(16 Zeichen 0-9 und a-f). Die Kennungen hier sind erfunden.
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
K1 = "a0000000000000e1"  # erfundene Kennungen von Test-EEGs
K2 = "b0000000000000e2"
KT = "c0000000000000e3"


@pytest.fixture(autouse=True)
def no_pause():
    with patch.object(eeg_history, "CHUNK_PAUSE", 0):
        yield


def _day(d: date, consumption: float = 1.0, complete: bool = True) -> dict:
    return {
        "date": d.isoformat(), "complete": complete,
        "consumptionKwh": consumption, "fromEegKwh": 0.25, "fromGridKwh": consumption - 0.25,
        "productionKwh": 0.5, "toEegKwh": 0.125, "toGridKwh": 0.0,
    }


def _empty(d: date) -> dict:
    """Tag ohne Werte der EEG, wie die Schnittstelle ihn liefert: Nullen, unvollständig."""
    return {
        "date": d.isoformat(), "complete": False, "eegShare": None,
        "consumptionKwh": 0, "fromEegKwh": 0, "fromGridKwh": 0, "productionKwh": 0, "toEegKwh": 0, "toGridKwh": 0,
    }


def _response(start: date, end: date, key: str | None = K1, overrides: dict | None = None,
              first_data: date | None = None) -> dict:
    days, d = [], start
    while d <= end:
        if first_data and d < first_data:
            days.append(_empty(d))
        else:
            days.append((overrides or {}).get(d) or _day(d))
        d += timedelta(days=1)
    return {"scope": "eeg", "unit": "kWh", "from": start.isoformat(), "to": end.isoformat(),
            "lastDataAt": (end - timedelta(days=4)).isoformat(), "eegKey": key, "days": days}


class FakeClient:
    """Nachbildung von energy_daily; zählt die Abfragen und kann Fehler werfen."""

    def __init__(self, key: str = K1, errors: dict | None = None, overrides: dict | None = None,
                 first_data: date | None = None, keys: dict | None = None) -> None:
        self.key = key
        self.calls: list[tuple[str, str, str | None]] = []
        self.errors = errors or {}
        self.overrides = overrides or {}
        self.first_data = first_data
        self.keys = keys or {}  # Abfrage Nr. -> andere Kennung

    async def energy_daily(self, day_from: str, day_to: str, scope: str | None = None) -> dict:
        self.calls.append((day_from, day_to, scope))
        if (error := self.errors.pop(len(self.calls), None)) is not None:
            raise error
        assert (date.fromisoformat(day_to) - date.fromisoformat(day_from)).days < 62  # Grenze der Schnittstelle
        key = self.keys.get(len(self.calls), self.key)
        return _response(date.fromisoformat(day_from), date.fromisoformat(day_to), key, self.overrides, self.first_data)


def _recent(key: str | None = K1, overrides: dict | None = None, today: date = TODAY) -> dict:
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
    await history.async_run(_recent(None), TODAY)  # Mitglied keiner EEG zugeordnet: eegKey null
    older_api = _recent()
    del older_api["eegKey"]  # ältere Schnittstelle ohne das Feld
    await history.async_run(older_api, TODAY)
    await history.async_run(None, TODAY)  # Abruf der Tageswerte fehlgeschlagen
    assert client.calls == []
    assert history.data == {}
    await async_wait_recording_done(hass)
    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    assert not [i for i in ids if i["statistic_id"].startswith("eeg_gruenlicht:eeg_")]


async def test_days_without_values_before_the_first_day_are_left_out(hass: HomeAssistant) -> None:
    first = date(2030, 5, 10)  # erster Tag mit Werten der EEG
    client = FakeClient(first_data=first)
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent(), TODAY)
    assert len(client.calls) == 6  # nichts abgelehnt, alle Abschnitte geholt
    rows = await _rows(hass, K1)
    assert _starts(rows)[0] == day_start(first)
    assert rows[0]["sum"] == pytest.approx(1.0)  # die Reihe beginnt beim ersten vollständigen Tag
    assert len(rows) == (TODAY - first).days and rows[-1]["sum"] == pytest.approx((TODAY - first).days)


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
    rows = await _rows(hass, K1)
    assert len(rows) == 364  # heute ist noch nicht vollständig
    assert rows[-1]["sum"] == pytest.approx(364.0)
    assert history.cursor == TODAY + timedelta(days=1)

    # Weitere Läufe nutzen nur noch den regelmäßigen Abruf: keine zusätzliche Abfrage.
    await history.async_run(_recent(today=TODAY + timedelta(days=1)), TODAY + timedelta(days=1))
    await history.async_run(_recent(today=TODAY + timedelta(days=2)), TODAY + timedelta(days=2))
    assert len(client.calls) == 6
    rows = await _rows(hass, K1)
    assert len(rows) == 366 and rows[-1]["sum"] == pytest.approx(366.0)


async def test_statistic_ids_contain_the_eeg_and_names(hass: HomeAssistant) -> None:
    history = EegHistory(hass, FakeClient(), "e1")
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        await history.async_run(_recent(), TODAY)
    await async_wait_recording_done(hass)
    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    ours = {i["statistic_id"]: i["name"] for i in ids if i["statistic_id"].startswith("eeg_gruenlicht:eeg_")}
    assert ours == {
        f"eeg_gruenlicht:eeg_{K1}_consumption": "EEG GrünLicht EEG gesamt: Verbrauch",
        f"eeg_gruenlicht:eeg_{K1}_from_eeg": "EEG GrünLicht EEG gesamt: Bezug aus der EEG",
        f"eeg_gruenlicht:eeg_{K1}_from_grid": "EEG GrünLicht EEG gesamt: Bezug aus dem Netz",
        f"eeg_gruenlicht:eeg_{K1}_production": "EEG GrünLicht EEG gesamt: Erzeugung",
        f"eeg_gruenlicht:eeg_{K1}_to_eeg": "EEG GrünLicht EEG gesamt: Einspeisung in die EEG",
        f"eeg_gruenlicht:eeg_{K1}_to_grid": "EEG GrünLicht EEG gesamt: Einspeisung ins Netz",
    }


async def test_corrected_and_late_day_in_the_middle_fix_all_later_sums(hass: HomeAssistant) -> None:
    history = EegHistory(hass, FakeClient(), "e1")
    late, corrected = TODAY - timedelta(days=20), TODAY - timedelta(days=10)
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        # Lauf 1: ein Tag in der Mitte noch unvollständig, ein anderer mit vorläufigem Wert.
        await history.async_run(_recent(overrides={late: _day(late, complete=False), corrected: _day(corrected, 5.0)}), TODAY)
        rows = await _rows(hass, K1)
        assert len(rows) == 28 and rows[-1]["sum"] == pytest.approx(27 * 1.0 + 5.0)
        # Lauf 2: der Tag kommt verspätet vollständig, der andere ist korrigiert.
        await history.async_run(_recent(overrides={late: _day(late, 3.0), corrected: _day(corrected, 2.0)}), TODAY)
    rows = await _rows(hass, K1)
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
    starts = _starts(await _rows(hass, K1))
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
    assert len(await _rows(hass, K1)) == 124  # 2 Abschnitte

    restarted = EegHistory(hass, client, "e1")  # Neustart von Home Assistant
    await restarted.async_load()
    await restarted.async_run(_recent(), TODAY)
    assert client.calls[3][0] == "2030-04-05"  # nicht von vorn
    assert len(client.calls) == 7
    rows = await _rows(hass, K1)
    assert len(rows) == 364 and rows[-1]["sum"] == pytest.approx(364.0)


async def test_range_the_api_does_not_deliver_is_skipped(hass: HomeAssistant) -> None:
    client = FakeClient(errors={1: GruenLichtRejected("out_of_range")})
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent(), TODAY)
    assert len(client.calls) == 6
    assert history.data["skipped_reason"] == "out_of_range"
    rows = await _rows(hass, K1)
    assert len(rows) == 364 - 62 and rows[-1]["sum"] == pytest.approx(302.0)


async def test_other_eeg_starts_a_new_series_and_same_eeg_continues(hass: HomeAssistant) -> None:
    with patch.object(eeg_history, "HISTORY_DAYS", 30):
        await EegHistory(hass, FakeClient(), "e1").async_run(_recent(), TODAY)
        # Neue Kopplung (neuer Eintrag) in derselben EEG: dieselbe Reihe, keine zweite.
        again = EegHistory(hass, FakeClient(), "e2")
        await again.async_run(_recent(today=TODAY + timedelta(days=1)), TODAY + timedelta(days=1))
        # Wechsel in eine andere EEG: neue Reihe ab 0, die alte bleibt unverändert.
        other = EegHistory(hass, FakeClient(K2), "e2")
        await other.async_load()
        await other.async_run(_recent(K2, today=TODAY + timedelta(days=2)), TODAY + timedelta(days=2))
    first = await _rows(hass, K1)
    assert len(first) == 30 and first[-1]["sum"] == pytest.approx(30.0)
    second = await _rows(hass, K2)
    assert len(second) == 29 and second[0]["sum"] == pytest.approx(1.0)
    await async_wait_recording_done(hass)
    ids = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    assert len([i for i in ids if i["statistic_id"].endswith("_consumption") and ":eeg_" in i["statistic_id"]]) == 2


async def test_key_change_between_chunks_stops_and_next_run_starts_a_new_series(hass: HomeAssistant) -> None:
    client = FakeClient(keys={3: K2})  # Abschnitt 3 kommt schon mit der neuen Kennung
    history = EegHistory(hass, client, "e1")
    await history.async_run(_recent(K1), TODAY)
    assert len(client.calls) == 3
    assert history.data == {}  # Stand verworfen, nichts vermischt
    assert len(await _rows(hass, K1)) == 124  # nur die Abschnitte 1 und 2 der bisherigen Reihe
    assert await _rows(hass, K2) == []

    restarted = EegHistory(hass, FakeClient(K2), "e1")
    await restarted.async_load()
    assert restarted.data == {}
    await restarted.async_run(_recent(K2), TODAY)
    second = await _rows(hass, K2)
    assert len(second) == 364 and second[0]["sum"] == pytest.approx(1.0)  # neue Reihe ab 0, von vorn
    assert len(await _rows(hass, K1)) == 124  # die bisherige bleibt unverändert


async def test_setup_backfills_and_diagnostics_show_state_without_key(hass: HomeAssistant, aioclient_mock) -> None:
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    from custom_components.eeg_gruenlicht.const import DOMAIN, TIMEZONE

    from custom_components.eeg_gruenlicht.diagnostics import async_get_config_entry_diagnostics

    from .test_receive import BASE, _setup

    today = dt_util.now(dt_util.get_time_zone(TIMEZONE)).date()  # Wiener Kalendertag, wie die Integration
    aioclient_mock.get(f"{BASE}/energy/daily?scope=eeg", json=_recent(KT, today=today))
    entry = await _setup(hass, aioclient_mock)

    calls = [str(c[1]) for c in aioclient_mock.mock_calls if "scope=eeg" in str(c[1])]
    assert len(calls) == 7  # regelmäßiger Abruf + 6 Abschnitte beim ersten Lauf
    rows = await _rows(hass, KT)
    assert rows and datetime.fromtimestamp(rows[-1]["start"], tz=timezone.utc) == day_start(today - timedelta(days=1))

    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_eeg_daily_consumption")
    assert hass.states.get(sensor).attributes["statistic_id"] == f"eeg_gruenlicht:eeg_{KT}_consumption"
    share = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_eeg_daily_eeg_share")
    assert "statistic_id" not in hass.states.get(share).attributes
    member = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "M-1_daily_consumption")
    assert "statistic_id" not in hass.states.get(member).attributes

    diag = await async_get_config_entry_diagnostics(hass, entry)
    history = diag["received"]["eeg_history"]
    assert history["active"] is True and history["covered_until"] == (today + timedelta(days=1)).isoformat()
    assert KT not in str(diag)


async def test_older_history_is_rebuilt_once_with_the_stricter_rule(hass: HomeAssistant) -> None:
    gap, dropped = TODAY - timedelta(days=200), TODAY - timedelta(days=100)
    # Stand vor dem Neuaufbau: ein Tag fehlte (damals unvollständig), ein anderer war vorhanden.
    old = EegHistory(hass, FakeClient(overrides={gap: _day(gap, complete=False)}), "e1")
    await old.async_run(_recent(), TODAY)
    old.data.pop("revision")  # so wie ihn 0.6.0 vor diesem Stand gespeichert hat
    await old._async_save()
    rows = await _rows(hass, K1)
    assert day_start(gap) not in _starts(rows) and day_start(dropped) in _starts(rows)

    # Neue Regel der Schnittstelle: der fehlende Tag ist vollständig, der andere nicht mehr.
    client = FakeClient(overrides={dropped: _day(dropped, complete=False)})
    new = EegHistory(hass, client, "e1")
    await new.async_load()
    await new.async_run(_recent(), TODAY)
    assert len(client.calls) == 6  # einmal 12 Monate neu geholt
    assert new.data["revision"] == eeg_history.HISTORY_REVISION
    rows = await _rows(hass, K1)
    starts = _starts(rows)
    assert day_start(gap) in starts and day_start(dropped) not in starts
    assert len(rows) == 363 and rows[-1]["sum"] == pytest.approx(363.0)
    assert [r["sum"] for r in rows] == pytest.approx([float(i + 1) for i in range(363)])  # stetig, ohne Altlasten

    # Weitere Läufe bauen nicht noch einmal neu auf.
    await new.async_run(_recent(), TODAY)
    again = EegHistory(hass, client, "e1")
    await again.async_load()
    await again.async_run(_recent(), TODAY)
    assert len(client.calls) == 6


async def test_interrupted_rebuild_resumes_without_clearing_again(hass: HomeAssistant) -> None:
    old = EegHistory(hass, FakeClient(), "e1")
    await old.async_run(_recent(), TODAY)
    old.data.pop("revision")
    await old._async_save()

    client = FakeClient(errors={3: GruenLichtConnectionError("HTTP 429", retry_after=60)})
    rebuild = EegHistory(hass, client, "e1")
    await rebuild.async_load()
    with patch.object(get_instance(hass), "async_clear_statistics", wraps=get_instance(hass).async_clear_statistics) as clear:
        await rebuild.async_run(_recent(), TODAY)
        assert clear.call_count == 1 and len(client.calls) == 3
        assert len(await _rows(hass, K1)) == 124  # nach dem Leeren nur die Abschnitte 1 und 2

        restarted = EegHistory(hass, client, "e1")
        await restarted.async_load()
        await restarted.async_run(_recent(), TODAY)
        assert clear.call_count == 1  # nicht noch einmal geleert
    assert client.calls[3][0] == "2030-04-05" and len(client.calls) == 7
    rows = await _rows(hass, K1)
    assert len(rows) == 364 and rows[-1]["sum"] == pytest.approx(364.0)


async def test_new_series_does_not_rebuild(hass: HomeAssistant) -> None:
    client = FakeClient()
    history = EegHistory(hass, client, "e1")
    with patch.object(get_instance(hass), "async_clear_statistics") as clear:
        await history.async_run(_recent(), TODAY)
        await history.async_run(_recent(), TODAY)
    clear.assert_not_called()
    assert history.data["revision"] == eeg_history.HISTORY_REVISION and len(client.calls) == 6

