"""Einrichtung: Kurzcode eingeben, im Portal bestätigen, fertig."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    DeviceSelector,
    DeviceSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
    TextSelectorConfig,
)
from homeassistant.util import dt as dt_util

from .api import (
    DeviceKey,
    GruenLichtClient,
    GruenLichtConnectionError,
    GruenLichtError,
    GruenLichtPairingDenied,
    GruenLichtRateLimited,
    normalize_code,
)
from .profile import (
    OPT_BATTERY_KWH,
    OPT_BUYER,
    OPT_CONSENT_AT,
    OPT_CONSENT_PURPOSE,
    OPT_DEVICES,
    OPT_FEED_IN_PRODUCT,
    OPT_FEED_IN_TARIFF,
    OPT_HAS_EV,
    OPT_HEAT_PUMP_KW,
    OPT_MANUAL,
    OPT_MEINE_ANGABEN,
    OPT_NOTES,
    OPT_PV_KWP,
    OPT_REPORT,
    OPT_SUPPLIER,
    OPT_SUPPLY_PRODUCT,
    OPT_SUPPLY_TARIFF,
    OPT_WALLBOX_KW,
    PURPOSE,
    RECIPIENTS,
    TARIFF_TYPES,
    TYPES_NOT_SENT,
    DEVICE_TYPES,
    consent_purpose,
    detect_devices,
    device_entry_ids,
)
from .grid import (
    OPT_GRID,
    OPT_GRID_CONSENT,
    OPT_GRID_CONSENT_AT,
    OPT_GRID_EXPORT,
    OPT_GRID_IMPORT,
    OPT_GRID_SIGNED,
    INIT_PARAGRAPH as GRID_INIT_PARAGRAPH,
    async_suggest_grid_sensors,
    grid_available,
)
from .sharing import sensor_problem
from .live import (
    KWP_RANGE,
    OPT_LIVE,
    OPT_LIVE_CONSENT,
    OPT_LIVE_CONSENT_AT,
    OPT_LIVE_KWP,
    OPT_LIVE_SENSOR,
    suggest_power_sensor,
)
from .summary import build_summary, device_label, language
from .const import (
    CONF_BASE_URL,
    CONF_CODE,
    CONF_FORECAST,
    CONF_IMPORT_ENERGY,
    CONF_SURPLUS_THRESHOLD,
    DEFAULT_SURPLUS_THRESHOLD,
    CONF_MEMBER_ID,
    CONF_PRIVATE_KEY,
    CONF_SESSION_TOKEN,
    DEFAULT_BASE_URL,
    DEVICE_LABEL,
    DOMAIN,
    PAIR_POLL_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

CODE_SCHEMA = vol.Schema({vol.Required(CONF_CODE): str})


class GruenLichtConfigFlow(ConfigFlow, domain=DOMAIN):
    """Kopplung mit der EEG über Kurzcode und Portal-Bestätigung."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return GruenLichtOptionsFlow()

    def __init__(self) -> None:
        self._base_url = DEFAULT_BASE_URL
        self._key: DeviceKey | None = None
        self._client: GruenLichtClient | None = None
        self._pairing: dict[str, Any] | None = None
        self._wait_task: asyncio.Task | None = None
        self._result: dict[str, Any] | None = None
        self._failure: str | None = None

    # --- Schritt 1: Kurzcode -------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_code_step("user", user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        self._base_url = entry_data.get(CONF_BASE_URL, DEFAULT_BASE_URL)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_code_step("reauth_confirm", user_input)

    async def _async_code_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            code = normalize_code(user_input[CONF_CODE])
            if code is None:
                errors[CONF_CODE] = "invalid_format"
            else:
                self._key = await self.hass.async_add_executor_job(DeviceKey.generate)
                self._client = GruenLichtClient(
                    async_get_clientsession(self.hass), self._base_url, self._key
                )
                try:
                    self._pairing = await self._client.start_pairing(code, DEVICE_LABEL)
                except GruenLichtPairingDenied:
                    errors["base"] = "invalid_code"
                except GruenLichtRateLimited:
                    errors["base"] = "too_many_attempts"
                except GruenLichtConnectionError:
                    errors["base"] = "cannot_connect"
                except GruenLichtError:
                    _LOGGER.exception("Unerwarteter Fehler beim Pairing")
                    errors["base"] = "unknown"
                else:
                    return await self.async_step_confirm()

        return self.async_show_form(step_id=step_id, data_schema=CODE_SCHEMA, errors=errors)

    # --- Schritt 2: auf die Bestätigung im Portal warten ---------------------

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._pairing is not None
        if self._wait_task is None:
            self._wait_task = self.hass.async_create_task(self._async_wait_for_portal())

        if not self._wait_task.done():
            return self.async_show_progress(
                step_id="confirm",
                progress_action="wait_confirm",
                description_placeholders={"pairing_code": str(self._pairing["pairingCode"])},
                progress_task=self._wait_task,
            )

        outcome, payload = self._wait_task.result()
        self._wait_task = None
        if outcome == "confirmed":
            self._result = payload
            return self.async_show_progress_done(next_step_id="finish")
        self._failure = outcome
        return self.async_show_progress_done(next_step_id="failed")

    async def _async_wait_for_portal(self) -> tuple[str, dict[str, Any] | None]:
        """Status abfragen, bis das Mitglied bestätigt, ablehnt oder es abläuft."""
        assert self._client is not None and self._pairing is not None
        pairing_id = str(self._pairing["pairingId"])
        deadline = asyncio.get_running_loop().time() + int(self._pairing.get("expiresIn", 120)) + 10
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(PAIR_POLL_SECONDS)
            try:
                data = await self._client.pairing_status(pairing_id)
            except GruenLichtConnectionError:
                continue  # kurzer Aussetzer, weiter warten
            except GruenLichtError:
                return "denied", None
            state = data.get("status")
            if state == "confirmed" and data.get("sessionToken"):
                return "confirmed", data
            if state == "rejected":
                return "rejected", None
            if state == "expired":
                return "expired", None
        return "expired", None

    async def async_step_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_abort(reason=f"pairing_{self._failure or 'denied'}")

    # --- Schritt 3: Eintrag anlegen ------------------------------------------

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._result is not None and self._key is not None and self._client is not None
        token = self._result["sessionToken"]
        member = self._result.get("member") or {}
        member_id = str(member.get("id", ""))
        data = {
            CONF_BASE_URL: self._base_url,
            CONF_SESSION_TOKEN: token,
            CONF_PRIVATE_KEY: self._key.to_pem(),
            CONF_MEMBER_ID: member_id,
        }

        await self.async_set_unique_id(member_id)
        if self.source == SOURCE_REAUTH:
            entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
            if entry is None or entry.unique_id != member_id:
                await self._async_discard_session(token)
                return self.async_abort(reason="wrong_member")
            return self.async_update_reload_and_abort(entry, data=data)

        if self._async_current_entries() and any(
            e.unique_id == member_id for e in self._async_current_entries()
        ):
            await self._async_discard_session(token)
            return self.async_abort(reason="already_configured")

        name = member.get("name") or "Mitglied"
        return self.async_create_entry(title=f"EEG GrünLicht – {name}", data=data)

    async def _async_discard_session(self, token: str) -> None:
        """Eine gerade ausgestellte, nicht gebrauchte Sitzung wieder abmelden."""
        assert self._client is not None
        self._client.session_token = token
        try:
            await self._client.logout()
        except GruenLichtError:
            _LOGGER.debug("Überzählige Sitzung konnte nicht abgemeldet werden")


NOT_SENT_NOTE = {"de": "wird derzeit nicht übertragen", "en": "currently not transmitted"}

DEVICE_FIELDS = (OPT_DEVICES, OPT_PV_KWP, OPT_BATTERY_KWH, OPT_HEAT_PUMP_KW, OPT_WALLBOX_KW, OPT_HAS_EV)
NUMBER_FIELDS = (OPT_PV_KWP, OPT_BATTERY_KWH, OPT_HEAT_PUMP_KW, OPT_WALLBOX_KW)
SUPPLY_FIELDS = (OPT_SUPPLIER, OPT_SUPPLY_PRODUCT, OPT_SUPPLY_TARIFF)
FEED_IN_FIELDS = (OPT_BUYER, OPT_FEED_IN_PRODUCT, OPT_FEED_IN_TARIFF)
NOTES_FIELDS = (OPT_NOTES,)
MANUAL_SECTION = "manual"


def _number(unit: str, maximum: float) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=0, max=maximum, step=0.1, unit_of_measurement=unit,
                             mode=NumberSelectorMode.BOX)
    )


def _no_value(value: Any) -> bool:
    """Leer heißt: nichts eingetragen. Bei Leistung und Kapazität zählt 0 dazu."""
    return value is None or value == "" or value == [] or (not isinstance(value, bool) and value == 0)


def _suggested(value: Any) -> dict[str, Any]:
    return {} if _no_value(value) else {"suggested_value": value}


def _without_zero(user_input: dict[str, Any]) -> dict[str, Any]:
    """Ein geleertes Zahlenfeld kann als 0 ankommen; gespeichert wird dann keine Angabe."""
    return {k: (None if k in NUMBER_FIELDS and _no_value(v) else v) for k, v in user_input.items()}


def _names(items: list[dict[str, Any]] | None) -> list[str]:
    return sorted({str(i.get("name")) for i in items or [] if i.get("name")})


def _company(items: list[dict[str, Any]] | None, company: str | None) -> dict[str, Any] | None:
    for item in items or []:
        if company and str(item.get("name", "")).casefold() == company.casefold():
            return item
    return None


def _products(items: list[dict[str, Any]] | None, company: str | None) -> list[str]:
    found = _company(items, company)
    return _names(found.get("products")) if found else []


def _free_text(items: list[dict[str, Any]] | None, company: str | None, product: str | None) -> bool:
    """Steht das gewählte Produkt im Katalog als „anderer Tarif“ (freeText)?"""
    found = _company(items, company)
    for prod in (found or {}).get("products") or []:
        if product and str(prod.get("name", "")).casefold() == product.casefold():
            return bool(prod.get("freeText"))
    return False


def _catalog_tariff(items: list[dict[str, Any]] | None, company: str | None, product: str | None) -> str | None:
    """Tarifart aus dem Katalog, wenn das Produkt dort eingeordnet ist."""
    found = _company(items, company)
    for prod in (found or {}).get("products") or []:
        if product and str(prod.get("name", "")).casefold() == product.casefold():
            value = prod.get("tariffType")
            return value if value in TARIFF_TYPES else None
    return None


class GruenLichtOptionsFlow(OptionsFlow):
    """Freigabe-Dialog in Schritten: Freigaben, Geräte, Verträge und Anmerkungen, Zusammenfassung.

    Welche Schritte vorkommen, legt `_steps` aus den Freigaben fest. Ein neuer
    Schritt (zum Beispiel für eine weitere Freigabe) kommt dort an seiner Stelle
    in die Liste; die übrigen Schritte gehen über `_async_next` weiter und
    müssen dafür nicht geändert werden.
    """

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._catalog: dict[str, Any] | None = None

    @property
    def _opts(self) -> dict[str, Any]:
        return {**self.config_entry.options, **self._data}

    def _take(self, fields: tuple[str, ...], user_input: dict[str, Any]) -> None:
        self._data.update({k: None for k in fields})
        self._data.update(user_input)

    # --- Ablauf -------------------------------------------------------------------

    def _steps(self) -> list[str]:
        opts = self._opts
        steps: list[str] = []
        if opts.get(OPT_REPORT) or opts.get(OPT_MEINE_ANGABEN):
            steps.append("devices")
        if opts.get(OPT_REPORT):
            steps += ["supply", "feed_in", "notes"]
        if opts.get(OPT_LIVE):
            steps.append("live_generation")
        if opts.get(OPT_GRID):
            steps.append("grid_sharing")
        steps.append("summary")
        return steps

    async def _async_next(self, after: str) -> ConfigFlowResult:
        steps = self._steps()
        index = steps.index(after) + 1 if after in steps else 0
        return await getattr(self, f"async_step_{steps[index]}")()

    async def _async_catalog(self) -> dict[str, Any]:
        if self._catalog is None:
            coordinator = getattr(self.config_entry, "runtime_data", None)
            client = getattr(coordinator, "client", None)
            self._catalog = (await client.contract_catalog() if client else None) or {}
        return self._catalog

    def _company_selector(self, names: list[str]) -> Any:
        if not names:
            return TextSelector()
        return SelectSelector(
            SelectSelectorConfig(options=names, custom_value=True, mode=SelectSelectorMode.DROPDOWN, sort=True)
        )

    def _tariff_selector(self) -> SelectSelector:
        return SelectSelector(
            SelectSelectorConfig(options=TARIFF_TYPES, translation_key="tariff_type",
                                 mode=SelectSelectorMode.DROPDOWN)
        )

    # --- Schritt 1: Freigaben -------------------------------------------------

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            if not grid_available():
                # Ohne Übertragung keine Einwilligung: eine früher gespeicherte endet hier.
                self._data[OPT_GRID] = False
            return await self._async_next("init")
        opts = self._opts
        grid_fields: dict[Any, Any] = {}
        if grid_available():
            grid_fields[vol.Required(OPT_GRID, default=bool(opts.get(OPT_GRID, False)))] = bool
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_IMPORT_ENERGY, default=opts.get(CONF_IMPORT_ENERGY, True)): bool,
                    vol.Required(CONF_FORECAST, default=bool(opts.get(CONF_FORECAST, False))): bool,
                    vol.Optional(
                        CONF_SURPLUS_THRESHOLD,
                        default=float(opts.get(CONF_SURPLUS_THRESHOLD) or DEFAULT_SURPLUS_THRESHOLD),
                    ): NumberSelector(
                        NumberSelectorConfig(min=0.1, max=1000, step=0.1, unit_of_measurement="kW",
                                             mode=NumberSelectorMode.BOX)
                    ),
                    vol.Required(OPT_REPORT, default=bool(opts.get(OPT_REPORT, False))): bool,
                    vol.Required(OPT_MEINE_ANGABEN, default=bool(opts.get(OPT_MEINE_ANGABEN, False))): bool,
                    vol.Required(OPT_LIVE, default=bool(opts.get(OPT_LIVE, False))): bool,
                    **grid_fields,
                }
            ),
            description_placeholders={
                "purpose": PURPOSE,
                "recipients": RECIPIENTS,
                "grid": GRID_INIT_PARAGRAPH[language(self.hass)] if grid_available() else "",
            },
        )

    # --- Schritt 2: Geräte ------------------------------------------------------

    def _manual_from_input(self, raw: dict[str, Any] | None) -> dict[str, list[str]]:
        """Zuordnung von Hand; das eigene Gerät „EEG GrünLicht“ zählt nicht."""
        dev_reg = dr.async_get(self.hass)
        own = self.config_entry.entry_id
        manual: dict[str, list[str]] = {}
        for dtype, ids in (raw or {}).items():
            if dtype not in DEVICE_TYPES:
                continue
            keep = [
                i for i in ([ids] if isinstance(ids, str) else ids or [])
                if (device := dev_reg.async_get(i)) is not None and own not in device_entry_ids(device)
            ]
            if keep:
                manual[dtype] = keep
        return manual

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            user_input = dict(user_input)
            self._data[OPT_MANUAL] = self._manual_from_input(user_input.pop(MANUAL_SECTION, None))
            self._take(DEVICE_FIELDS, _without_zero(user_input))
            return await self._async_next("devices")

        opts = self._opts
        lang = language(self.hass)
        manual = opts.get(OPT_MANUAL) or {}
        detected = [d for d in detect_devices(self.hass, manual) if not d.manual]
        selected = set(opts.get(OPT_DEVICES) or [])
        chosen = [d.key for d in detected if not selected or d.keys & selected]
        schema: dict[Any, Any] = {}
        if detected:
            options = []
            for d in detected:
                label = device_label(d, lang)
                if d.type in TYPES_NOT_SENT:
                    label += f" – {NOT_SENT_NOTE[lang]}"
                options.append(SelectOptionDict(value=d.key, label=label))
            schema[vol.Optional(OPT_DEVICES, default=chosen)] = SelectSelector(
                SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
            )
        # Obergrenzen wie in „Meine Angaben" (eeg-stack weist größere Werte ab).
        schema[vol.Optional(OPT_PV_KWP, description=_suggested(opts.get(OPT_PV_KWP)))] = _number("kWp", 100)
        schema[vol.Optional(OPT_BATTERY_KWH, description=_suggested(opts.get(OPT_BATTERY_KWH)))] = _number("kWh", 200)
        schema[vol.Optional(OPT_HEAT_PUMP_KW, description=_suggested(opts.get(OPT_HEAT_PUMP_KW)))] = _number("kW", 20)
        schema[vol.Optional(OPT_WALLBOX_KW, description=_suggested(opts.get(OPT_WALLBOX_KW)))] = _number("kW", 22)
        schema[vol.Optional(OPT_HAS_EV, default=bool(opts.get(OPT_HAS_EV, False)))] = bool
        schema[vol.Optional(MANUAL_SECTION)] = section(
            vol.Schema(
                {
                    vol.Optional(dtype, description=_suggested(manual.get(dtype))): DeviceSelector(
                        DeviceSelectorConfig(multiple=True)
                    )
                    for dtype in DEVICE_TYPES
                }
            ),
            {"collapsed": not manual},
        )
        return self.async_show_form(
            step_id="devices",
            data_schema=vol.Schema(schema),
            description_placeholders={"count": str(len(detected))},
        )

    # --- Schritt 3: Verträge und Anmerkungen (nur Haushaltsprofil) ----------------

    async def async_step_supply(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        catalog = await self._async_catalog()
        suppliers = catalog.get("suppliers")
        if user_input is not None:
            self._take(SUPPLY_FIELDS, user_input)
            # Mit Katalog fragt der Folgeschritt das Produkt ab: als Auswahl, wenn
            # der Lieferant dort Produkte hat, sonst als Freitext.
            if suppliers and user_input.get(OPT_SUPPLIER):
                return await self.async_step_supply_product()
            return await self._async_next("supply")

        opts = self._opts
        schema: dict[Any, Any] = {
            vol.Optional(OPT_SUPPLIER, description=_suggested(opts.get(OPT_SUPPLIER))): self._company_selector(_names(suppliers)),
        }
        if not suppliers:
            schema[vol.Optional(OPT_SUPPLY_PRODUCT, description=_suggested(opts.get(OPT_SUPPLY_PRODUCT)))] = TextSelector()
        schema[vol.Optional(OPT_SUPPLY_TARIFF, default=opts.get(OPT_SUPPLY_TARIFF) or "unknown")] = self._tariff_selector()
        return self.async_show_form(step_id="supply", data_schema=vol.Schema(schema))

    async def async_step_supply_product(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data[OPT_SUPPLY_PRODUCT] = user_input.get(OPT_SUPPLY_PRODUCT)
            if _free_text((self._catalog or {}).get("suppliers"), self._opts.get(OPT_SUPPLIER), self._data[OPT_SUPPLY_PRODUCT]):
                return await self.async_step_supply_product_text()
            self._fill_tariff(OPT_SUPPLY_TARIFF, "suppliers", OPT_SUPPLIER, OPT_SUPPLY_PRODUCT)
            return await self._async_next("supply")
        catalog = await self._async_catalog()
        products = _products(catalog.get("suppliers"), self._opts.get(OPT_SUPPLIER))
        return self.async_show_form(
            step_id="supply_product",
            data_schema=vol.Schema(
                {
                    vol.Optional(OPT_SUPPLY_PRODUCT, description=_suggested(self.config_entry.options.get(OPT_SUPPLY_PRODUCT))): self._company_selector(products),
                }
            ),
            description_placeholders={"company": str(self._opts.get(OPT_SUPPLIER))},
        )

    async def async_step_feed_in(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        catalog = await self._async_catalog()
        buyers = catalog.get("feedInBuyers")
        if user_input is not None:
            self._take(FEED_IN_FIELDS, user_input)
            if buyers and user_input.get(OPT_BUYER):
                return await self.async_step_feed_in_product()
            return await self._async_next("feed_in")

        opts = self._opts
        schema: dict[Any, Any] = {
            vol.Optional(OPT_BUYER, description=_suggested(opts.get(OPT_BUYER))): self._company_selector(_names(buyers)),
        }
        if not buyers:
            schema[vol.Optional(OPT_FEED_IN_PRODUCT, description=_suggested(opts.get(OPT_FEED_IN_PRODUCT)))] = TextSelector()
        schema[vol.Optional(OPT_FEED_IN_TARIFF, default=opts.get(OPT_FEED_IN_TARIFF) or "unknown")] = self._tariff_selector()
        return self.async_show_form(step_id="feed_in", data_schema=vol.Schema(schema))

    async def async_step_feed_in_product(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data[OPT_FEED_IN_PRODUCT] = user_input.get(OPT_FEED_IN_PRODUCT)
            if _free_text((self._catalog or {}).get("feedInBuyers"), self._opts.get(OPT_BUYER), self._data[OPT_FEED_IN_PRODUCT]):
                return await self.async_step_feed_in_product_text()
            self._fill_tariff(OPT_FEED_IN_TARIFF, "feedInBuyers", OPT_BUYER, OPT_FEED_IN_PRODUCT)
            return await self._async_next("feed_in")
        catalog = await self._async_catalog()
        products = _products(catalog.get("feedInBuyers"), self._opts.get(OPT_BUYER))
        return self.async_show_form(
            step_id="feed_in_product",
            data_schema=vol.Schema(
                {
                    vol.Optional(OPT_FEED_IN_PRODUCT, description=_suggested(self.config_entry.options.get(OPT_FEED_IN_PRODUCT))): self._company_selector(products),
                }
            ),
            description_placeholders={"company": str(self._opts.get(OPT_BUYER))},
        )

    async def async_step_supply_product_text(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """„anderer Tarif“: den Produktnamen frei eintragen."""
        if user_input is not None:
            self._data[OPT_SUPPLY_PRODUCT] = (user_input.get(OPT_SUPPLY_PRODUCT) or "").strip() or None
            return await self._async_next("supply")
        return self.async_show_form(
            step_id="supply_product_text",
            data_schema=vol.Schema({vol.Optional(OPT_SUPPLY_PRODUCT): TextSelector()}),
            description_placeholders={"company": str(self._opts.get(OPT_SUPPLIER))},
        )

    async def async_step_feed_in_product_text(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """„anderer Tarif“ bei der Einspeisung: den Produktnamen frei eintragen."""
        if user_input is not None:
            self._data[OPT_FEED_IN_PRODUCT] = (user_input.get(OPT_FEED_IN_PRODUCT) or "").strip() or None
            return await self._async_next("feed_in")
        return self.async_show_form(
            step_id="feed_in_product_text",
            data_schema=vol.Schema({vol.Optional(OPT_FEED_IN_PRODUCT): TextSelector()}),
            description_placeholders={"company": str(self._opts.get(OPT_BUYER))},
        )

    def _fill_tariff(self, tariff_key: str, section_key: str, company_key: str, product_key: str) -> None:
        """Weiß das Mitglied die Tarifart nicht, sie aber der Katalog, wird sie übernommen."""
        if self._data.get(tariff_key) not in (None, "unknown"):
            return
        known = _catalog_tariff(
            (self._catalog or {}).get(section_key), self._data.get(company_key), self._data.get(product_key)
        )
        if known:
            self._data[tariff_key] = known

    async def async_step_notes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._take(NOTES_FIELDS, user_input)
            return await self._async_next("notes")
        return self.async_show_form(
            step_id="notes",
            data_schema=vol.Schema(
                {
                    vol.Optional(OPT_NOTES, description=_suggested(self._opts.get(OPT_NOTES))): TextSelector(
                        TextSelectorConfig(multiline=True)
                    )
                }
            ),
        )

    # --- Schritt 4: Live-Erzeugung teilen (Ziel „EEG-Prognose“) ---------------------

    async def async_step_live_generation(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if problem := sensor_problem(self.hass, user_input.get(OPT_LIVE_SENSOR), allow_energy=False):
                errors[OPT_LIVE_SENSOR] = problem
            elif not user_input.get(OPT_LIVE_CONSENT):
                errors["base"] = "consent_required"
            else:
                self._data.update(
                    {
                        OPT_LIVE_SENSOR: user_input[OPT_LIVE_SENSOR],
                        OPT_LIVE_KWP: round(float(user_input[OPT_LIVE_KWP]), 2),
                        OPT_LIVE_CONSENT: True,
                    }
                )
                return await self._async_next("live_generation")
        opts = self._opts
        previous = self.config_entry.options
        sensor = opts.get(OPT_LIVE_SENSOR) or suggest_power_sensor(self.hass, opts)
        kwp = opts.get(OPT_LIVE_KWP) or opts.get(OPT_PV_KWP)
        low, high = KWP_RANGE
        return self.async_show_form(
            step_id="live_generation",
            data_schema=vol.Schema(
                {
                    vol.Required(OPT_LIVE_SENSOR, description=_suggested(sensor)): EntitySelector(
                        EntitySelectorConfig(domain="sensor", device_class="power")
                    ),
                    vol.Required(OPT_LIVE_KWP, description=_suggested(kwp)): NumberSelector(
                        NumberSelectorConfig(min=low, max=high, step=0.1, unit_of_measurement="kWp",
                                             mode=NumberSelectorMode.BOX)
                    ),
                    vol.Required(
                        OPT_LIVE_CONSENT,
                        default=bool(previous.get(OPT_LIVE) and previous.get(OPT_LIVE_CONSENT_AT)),
                    ): bool,
                }
            ),
            errors=errors,
        )

    # --- Live-Netzbezug teilen (Ziel „EEG-Prognose“) ------------------------------

    async def async_step_grid_sharing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            export = user_input.get(OPT_GRID_EXPORT) or None
            signed = bool(user_input.get(OPT_GRID_SIGNED))
            if problem := sensor_problem(self.hass, user_input.get(OPT_GRID_IMPORT), allow_energy=True):
                errors[OPT_GRID_IMPORT] = problem
            elif signed and sensor_problem(self.hass, user_input.get(OPT_GRID_IMPORT), allow_energy=False):
                errors[OPT_GRID_IMPORT] = "signed_needs_power"
            elif signed and export:
                errors[OPT_GRID_EXPORT] = "signed_with_export"
            elif export and (problem := sensor_problem(self.hass, export, allow_energy=True)):
                errors[OPT_GRID_EXPORT] = problem
            elif export and export == user_input.get(OPT_GRID_IMPORT):
                errors[OPT_GRID_EXPORT] = "same_sensor"
            elif not user_input.get(OPT_GRID_CONSENT):
                errors["base"] = "consent_required"
            else:
                self._data.update(
                    {
                        OPT_GRID_IMPORT: user_input[OPT_GRID_IMPORT],
                        OPT_GRID_EXPORT: export,
                        OPT_GRID_SIGNED: signed,
                        OPT_GRID_CONSENT: True,
                    }
                )
                return await self._async_next("grid_sharing")
        opts = self._opts
        previous = self.config_entry.options
        consent = bool(previous.get(OPT_GRID) and previous.get(OPT_GRID_CONSENT_AT))
        if user_input is not None:
            # Nach einem Fehler bleibt stehen, was das Mitglied gewählt hat.
            import_sensor, export_sensor = user_input.get(OPT_GRID_IMPORT), user_input.get(OPT_GRID_EXPORT)
            signed = bool(user_input.get(OPT_GRID_SIGNED))
            consent = bool(user_input.get(OPT_GRID_CONSENT))
        else:
            import_sensor, export_sensor = opts.get(OPT_GRID_IMPORT), opts.get(OPT_GRID_EXPORT)
            signed = bool(opts.get(OPT_GRID_SIGNED))
            if not import_sensor:
                import_sensor, export_sensor, signed = await async_suggest_grid_sensors(self.hass)
        selector = EntitySelector(EntitySelectorConfig(domain="sensor", device_class=["power", "energy"]))
        return self.async_show_form(
            step_id="grid_sharing",
            data_schema=vol.Schema(
                {
                    vol.Required(OPT_GRID_IMPORT, description=_suggested(import_sensor)): selector,
                    vol.Optional(OPT_GRID_EXPORT, description=_suggested(export_sensor)): selector,
                    vol.Required(OPT_GRID_SIGNED, default=signed): bool,
                    vol.Required(OPT_GRID_CONSENT, default=consent): bool,
                }
            ),
            errors=errors,
        )

    # --- Schritt 5: Zusammenfassung ------------------------------------------------

    async def async_step_summary(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._finish()
        return self.async_show_form(
            step_id="summary",
            data_schema=vol.Schema({}),
            description_placeholders={
                "summary": build_summary(self.hass, self._opts, dict(self.config_entry.options))
            },
        )

    # --- Abschluss ----------------------------------------------------------------

    def _finish(self) -> ConfigFlowResult:
        data = self._opts
        previous = self.config_entry.options
        now = dt_util.utcnow().isoformat()
        if data.get(OPT_REPORT):
            # Einwilligung beim ersten Einschalten; neu, wenn sich der Zweck geändert hat
            # (das Mitglied hat den erweiterten Zweck im Dialog gesehen und bestätigt).
            if (
                not previous.get(OPT_REPORT)
                or not data.get(OPT_CONSENT_AT)
                or consent_purpose(dict(previous)) != PURPOSE
            ):
                data[OPT_CONSENT_AT] = now
            data[OPT_CONSENT_PURPOSE] = PURPOSE
        else:
            data[OPT_CONSENT_AT] = None
            data[OPT_CONSENT_PURPOSE] = None
        if data.get(OPT_LIVE):
            if not previous.get(OPT_LIVE) or not data.get(OPT_LIVE_CONSENT_AT):
                data[OPT_LIVE_CONSENT_AT] = now
        else:
            data[OPT_LIVE_CONSENT_AT] = None
            data[OPT_LIVE_CONSENT] = False
        if data.get(OPT_GRID):
            if not previous.get(OPT_GRID) or not data.get(OPT_GRID_CONSENT_AT):
                data[OPT_GRID_CONSENT_AT] = now
        else:
            data[OPT_GRID_CONSENT_AT] = None
            data[OPT_GRID_CONSENT] = False
        return self.async_create_entry(data=data)
