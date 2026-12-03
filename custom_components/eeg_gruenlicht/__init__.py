"""EEG GrünLicht — Home-Assistant-Integration.

Stufe 1: Kopplung mit dem Mitgliedskonto, Mitgliedsdaten als Sensoren.
Stufe 2: Viertelstundenwerte der EEG als Langzeitstatistik (abschaltbar).
Stufe 3: Haushaltsprofil (Geräte, Lieferverträge) an die EEG — nur nach Freigabe.
Ab 0.4.0: Geräte in „Meine Angaben" (eigene Freigabe) und Statusmeldung
(Version, welche Freigaben an sind) für die Mitgliederverwaltung.
Ab 0.5.0: Ergebnis jeder Meldung als Meldung in Home Assistant und als Diagnose-Sensor;
Tageswerte, Überschuss-Vorschau der EEG und die Freigabe „Live-Erzeugung teilen“.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
    async_track_time_interval,
)

from .api import DeviceKey, GruenLichtAuthError, GruenLichtClient, GruenLichtError
from .const import (
    CONF_BASE_URL,
    CONF_FORECAST,
    CONF_IMPORT_ENERGY,
    CONF_MEMBER_ID,
    CONF_PRIVATE_KEY,
    CONF_SESSION_TOKEN,
    IMPORT_INTERVAL,
    VERSION,
)
from .coordinator import GruenLichtCoordinator
from .daily import DAILY_INTERVAL, SCOPE_EEG, DailyValues
from .eeg_history import EegHistory
from .forecast import FORECAST_MINUTES, SurplusForecast
from .grid import TRANSPORT as GRID_TRANSPORT, GridReporter, grid_configured
from .live import LIVE_MINUTES, LiveGenerationReporter, live_configured
from .meine_angaben import MeineAngabenReporter
from .profile import OPT_MEINE_ANGABEN, OPT_REPORT, ProfileReporter
from .statistics import StatisticsImporter

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

PROFILE_INTERVAL = timedelta(hours=24)

type GruenLichtConfigEntry = ConfigEntry[GruenLichtCoordinator]


def _client(hass: HomeAssistant, entry: ConfigEntry, key: DeviceKey) -> GruenLichtClient:
    return GruenLichtClient(
        async_get_clientsession(hass),
        entry.data[CONF_BASE_URL],
        key,
        entry.data[CONF_SESSION_TOKEN],
    )


def import_enabled(entry: ConfigEntry) -> bool:
    return bool(entry.options.get(CONF_IMPORT_ENERGY, True))


def status_payload(entry: ConfigEntry) -> dict[str, object]:
    """Was die Verwaltung über diese Instanz sieht: Version und Freigaben."""
    return {
        "pluginVersion": VERSION,
        "importEnergy": import_enabled(entry),
        "reportProfile": bool(entry.options.get(OPT_REPORT)),
        "meineAngaben": bool(entry.options.get(OPT_MEINE_ANGABEN)),
        "liveGeneration": live_configured(dict(entry.options)),
        "forecast": forecast_enabled(entry),
        "controllable": False,
        # Das Feld für den Live-Netzbezug legt der Vertrag der API fest (grid.GridTransport).
        **({GRID_TRANSPORT.status_field: grid_configured(dict(entry.options))} if GRID_TRANSPORT.status_field else {}),
    }


def forecast_enabled(entry: ConfigEntry) -> bool:
    # Erst nach dem Einschalten im Dialog: ungefragt legt das Plugin keine Vorschau ab.
    return bool(entry.options.get(CONF_FORECAST, False))


async def async_setup_entry(hass: HomeAssistant, entry: GruenLichtConfigEntry) -> bool:
    key = await hass.async_add_executor_job(DeviceKey.from_pem, entry.data[CONF_PRIVATE_KEY])
    client = _client(hass, entry, key)
    coordinator = GruenLichtCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    importer = StatisticsImporter(hass, client, entry.data[CONF_MEMBER_ID], entry.entry_id)
    await importer.async_load()
    coordinator.importer = importer

    reporter = ProfileReporter(hass, client, entry)
    await reporter.async_load()
    coordinator.reporter = reporter
    meine_angaben = MeineAngabenReporter(hass, client, entry)
    await meine_angaben.async_load()
    coordinator.meine_angaben = meine_angaben
    live = LiveGenerationReporter(hass, client, entry)
    await live.async_load()
    coordinator.live = live
    grid = GridReporter(hass, client, entry)
    await grid.async_load()
    coordinator.grid = grid
    coordinator.daily = DailyValues(client) if import_enabled(entry) else None
    history = EegHistory(hass, client, entry.entry_id)
    await history.async_load()
    coordinator.eeg_history = history
    coordinator.forecast = SurplusForecast(client) if forecast_enabled(entry) else None

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    retry: dict[str, object] = {}

    async def _async_profile(_now: datetime | None = None) -> None:
        if cancel := retry.pop("cancel", None):
            cancel()  # type: ignore[operator]
        try:
            await client.put_status(status_payload(entry))
        except GruenLichtAuthError:
            entry.async_start_reauth(hass)
            return
        except GruenLichtError as err:
            _LOGGER.debug("Status nicht gemeldet: %s", err)
        for name, job in (("Haushaltsprofil", reporter), ("Meine Angaben", meine_angaben)):
            try:
                await job.async_sync()
            except GruenLichtAuthError:
                entry.async_start_reauth(hass)
                break
            except GruenLichtError as err:
                _LOGGER.warning("%s nicht gemeldet: %s", name, err)
        coordinator.async_update_listeners()
        # Fehlgeschlagen oder „wird nachgereicht“: nach etwa einer Stunde erneut, nicht erst morgen.
        delays = [d for d in (reporter.retry_in, meine_angaben.retry_in) if d]
        if delays:
            retry["cancel"] = async_call_later(hass, max(60.0, min(delays)), _async_profile)

    entry.async_on_unload(lambda: (retry.pop("cancel", lambda: None))())  # type: ignore[operator]

    async def _async_live(_now: datetime | None = None) -> None:
        for job in (live, grid):
            try:
                await job.async_sync()
            except GruenLichtAuthError:
                entry.async_start_reauth(hass)
                break
            except GruenLichtError as err:
                _LOGGER.warning("%s: %s", job.label, err)
        coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_change(hass, _async_live, minute=LIVE_MINUTES, second=0))
    entry.async_create_background_task(hass, _async_live(), "eeg_gruenlicht_live")

    if coordinator.forecast is not None:
        forecast = coordinator.forecast

        async def _async_forecast(_now: datetime | None = None) -> None:
            try:
                await forecast.async_refresh()
            except GruenLichtAuthError:
                entry.async_start_reauth(hass)
            coordinator.async_update_listeners()

        entry.async_on_unload(async_track_time_change(hass, _async_forecast, minute=FORECAST_MINUTES, second=0))
        entry.async_create_background_task(hass, _async_forecast(), "eeg_gruenlicht_forecast")

    if coordinator.daily is not None:
        daily = coordinator.daily

        async def _async_daily(_now: datetime | None = None) -> None:
            try:
                await daily.async_refresh()
                coordinator.async_update_listeners()
                # Verlauf der EEG-Tageswerte: nutzt die eben geholten 30 Tage, holt beim ersten Lauf nach.
                await history.async_run(daily.data.get(SCOPE_EEG))
            except GruenLichtAuthError:
                entry.async_start_reauth(hass)
            except GruenLichtError as err:
                _LOGGER.warning("Verlauf der Tageswerte der EEG nicht aktualisiert: %s", err)
            coordinator.async_update_listeners()

        entry.async_on_unload(async_track_time_interval(hass, _async_daily, DAILY_INTERVAL))
        entry.async_create_background_task(hass, _async_daily(), "eeg_gruenlicht_daily")

    # Geräte ändern sich selten; einmal täglich aktualisieren reicht.
    entry.async_on_unload(async_track_time_interval(hass, _async_profile, PROFILE_INTERVAL))
    entry.async_create_background_task(hass, _async_profile(), "eeg_gruenlicht_profile")

    if import_enabled(entry):

        async def _async_import(_now: datetime | None = None) -> None:
            try:
                await importer.async_run()
            except GruenLichtAuthError:
                entry.async_start_reauth(hass)
            except GruenLichtError as err:
                _LOGGER.warning("Import der Viertelstundenwerte fehlgeschlagen: %s", err)
            finally:
                coordinator.async_update_listeners()

        entry.async_on_unload(async_track_time_interval(hass, _async_import, IMPORT_INTERVAL))

        @callback
        def _start(_event=None) -> None:
            entry.async_create_background_task(hass, _async_import(), "eeg_gruenlicht_import")

        _start()

    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: GruenLichtConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Beim Entfernen: Profil löschen, „Meine Angaben“ und Live-Erzeugung beenden, Sitzung abmelden."""
    try:
        key = await hass.async_add_executor_job(DeviceKey.from_pem, entry.data[CONF_PRIVATE_KEY])
        client = _client(hass, entry, key)
        await ProfileReporter(hass, client, entry).async_remove()
        await MeineAngabenReporter(hass, client, entry).async_remove()
        await LiveGenerationReporter(hass, client, entry).async_remove()
        await GridReporter(hass, client, entry).async_remove()
        await client.logout()
    except (GruenLichtError, KeyError, ValueError):
        _LOGGER.info("Sitzung bei der EEG konnte nicht abgemeldet werden; im Portal trennen")
    importer = StatisticsImporter(hass, None, entry.data.get(CONF_MEMBER_ID, ""), entry.entry_id)  # type: ignore[arg-type]
    await importer.async_remove_store()
    # Nur der Stand des Nachholens; die Statistiken selbst bleiben in Home Assistant.
    await EegHistory(hass, None, entry.entry_id).async_remove_store()  # type: ignore[arg-type]
