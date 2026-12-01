"""Stufe 3: Haushaltsprofil an die EEG melden (nur nach Freigabe).

Das Plugin erkennt die Energiegeräte aus der Geräteliste von Home Assistant,
ergänzt sie um die Angaben aus dem Freigabe-Dialog (Leistungen, Lieferverträge)
und schickt das Ergebnis an die GrünLicht-API. Laufende Messwerte und
Seriennummern werden nie übertragen.

Ist ein Gerät über zwei Integrationen eingebunden (zum Beispiel Fronius und
Fronius Modbus), führt die Erkennung die Einträge zusammen: bei gleicher
Seriennummer immer, ohne Seriennummer bei gleichem Typ, Hersteller und Modell
aus verschiedenen Integrationen. Die Seriennummer dient nur diesem Abgleich.
Was die Erkennung nicht findet, ordnet das Mitglied im Dialog von Hand zu.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import GruenLichtAuthError, GruenLichtClient, GruenLichtError, GruenLichtRejected
from .const import DOMAIN, VERSION
from .results import ACCEPTED, FAILED, KIND_PROFILE, REJECTED, WITHDRAWN, ReportResult, notify, signature

_LOGGER = logging.getLogger(__name__)

# Zweck und Empfänger — stehen auch im Freigabe-Dialog; der Zweck geht mit der Meldung mit.
# Gemeldet wird der Zweck, in den das Mitglied eingewilligt hat: Wer vor 0.5.0
# eingewilligt hat, meldet den bisherigen Zweck, bis es den Dialog neu bestätigt.
# Wortgleich mit der Datenschutzerklärung der EEG.
PURPOSE = "individuellere Angebote der EEG und die Gestaltung der EEG-Tarife"
LEGACY_PURPOSE = "individuellere Angebote der EEG"
RECIPIENTS = (
    "Vorstand der EEG und Berechtigte; Stromlieferant und Tarif sehen außerdem "
    "Administratoren der EEG-Verwaltung in einer Auswertung der Tarife"
)

# Gerätetypen
INVERTER = "inverter"
BATTERY = "battery"
HEAT_PUMP = "heat_pump"
WALLBOX = "wallbox"
EV = "electric_vehicle"
METER = "meter"
AIR_CONDITIONER = "air_conditioner"
DEVICE_TYPES = (INVERTER, BATTERY, HEAT_PUMP, WALLBOX, EV, METER, AIR_CONDITIONER)

# Typen, die das Plugin erkennt und anzeigt, aber noch nicht an die EEG sendet,
# solange die GrünLicht-API sie nicht ausdrücklich annimmt.
TYPES_NOT_SENT: frozenset[str] = frozenset()

# Je Integration ein Gerät dieses Typs; die anderen Typen zählen je Gerät
# (mehrere Wechselrichter, Batterien, Zähler, Klimaanlagen).
_PER_DEVICE = (INVERTER, BATTERY, METER, AIR_CONDITIONER)

# Integrationen, deren Geräte eindeutig einem Typ zugehören.
DOMAIN_TYPES: dict[str, str] = {
    # Wärmepumpen
    "luxtronik": HEAT_PUMP, "luxtronik2": HEAT_PUMP,
    "nibe_heatpump": HEAT_PUMP, "myuplink": HEAT_PUMP, "vicare": HEAT_PUMP,
    "mypyllant": HEAT_PUMP, "stiebel_eltron": HEAT_PUMP, "idm_heatpump": HEAT_PUMP,
    "ochsner": HEAT_PUMP, "lambda_heat_pumps": HEAT_PUMP,
    # Wallboxen
    "evcc": WALLBOX, "go_e": WALLBOX, "goecharger": WALLBOX, "go_echarger": WALLBOX,
    "easee": WALLBOX, "keba": WALLBOX, "wallbox": WALLBOX, "zaptec": WALLBOX,
    "ocpp": WALLBOX, "nrgkick": WALLBOX, "openwb": WALLBOX, "webasto_unite": WALLBOX,
    # E-Autos
    "tesla_fleet": EV, "teslemetry": EV, "tessie": EV, "bmw_connected_drive": EV,
    "volvo": EV, "renault": EV, "kia_uvo": EV, "hyundai_kia_connect": EV,
    "volkswagen_we_connect_id": EV, "audiconnect": EV, "mercedes_me": EV, "skoda_connect": EV,
}

# Integrationen von Wechselrichtern; ihre Geräte werden nach Modell weiter unterschieden.
INVERTER_DOMAINS = {
    "fronius", "sma", "solaredge", "huawei_solar", "enphase_envoy", "kostal_plenticore",
    "growatt_server", "solax", "goodwe", "sungrow", "solarman", "victron", "sonnen",
    "senec", "e3dc", "fronius_modbus", "solarlog", "apsystems", "hoymiles",
    # Hoymiles-Mikrowechselrichter über ihre DTU
    "opendtu", "ahoy_dtu", "ahoydtu", "hoymiles_wifi",
}

# Daikin Onecta bindet Wärmepumpen (Altherma) und Klimaanlagen (Split-Geräte) ein.
DAIKIN_ONECTA = "daikin_onecta"
# ebusd liest Heizungen über den eBUS (Vaillant, Saunier Duval …); nur Wärmepumpen zählen.
EBUSD = "ebusd"

_RE_METER = re.compile(r"smart ?meter|zähler|meter ts|energy ?meter", re.I)
_RE_BATTERY = re.compile(r"batter|speicher|storage|powerwall|byd|battery-box", re.I)
_RE_GATEWAY = re.compile(r"gateway|datalogger|solarnet|brp\d|bridge|hub|dtu", re.I)
_RE_HEAT_PUMP = re.compile(r"wärmepumpe|heat ?pump|altherma|vitocal|arotherm|luxtronik", re.I)
_RE_WALLBOX = re.compile(r"wallbox|charger|ladestation|evse", re.I)
_RE_CAPACITY = re.compile(r"capacit|kapazit", re.I)
_RE_MICRO_INVERTER = re.compile(r"hoymiles|\bhm[st]?-\d", re.I)
_RE_DAIKIN_HEAT_PUMP = re.compile(r"altherma|hydro|indoor ?unit|outdoor ?unit|brp069a", re.I)
_RE_DAIKIN_AIR_CONDITIONER = re.compile(
    r"split|klima|air ?condition|\bdx\d|perfera|emura|stylish|sensira|comfora|ururu|\bftx|\batx|\bctx|brp069[bc]",
    re.I,
)
_RE_EBUS_MAKERS = re.compile(r"vaillant|saunier|bulex|\bawb\b", re.I)
_RE_EBUS_HEAT_PUMP = re.compile(
    r"\bhmu|arotherm|flexotherm|flexocompact|recocompact|versotherm|geotherm|wärmepumpe|heat ?pump", re.I
)


@dataclass
class DetectedDevice:
    """Ein erkanntes oder von Hand zugeordnetes Energiegerät."""

    key: str                      # stabile ID innerhalb von Home Assistant (device_id)
    type: str
    manufacturer: str | None
    model: str | None
    name: str | None
    integration: str
    attributes: dict[str, Any] = field(default_factory=dict)
    # Nur lokal, nie in der Meldung:
    serial: str | None = None
    aliases: list[str] = field(default_factory=list)       # device_ids zusammengeführter Einträge
    integrations: list[str] = field(default_factory=list)  # alle Integrationen dieses Geräts
    manual: bool = False                                     # von Hand zugeordnet
    merge_reasons: list[str] = field(default_factory=list)   # warum Einträge zusammengeführt wurden

    @property
    def label(self) -> str:
        parts = [p for p in (self.manufacturer, self.model or self.name) if p]
        return " ".join(parts) or self.integration

    @property
    def keys(self) -> set[str]:
        return {self.key, *self.aliases}

    def as_payload(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "integration": self.integration,
            "attributes": self.attributes,
        }


def _text(device: dr.DeviceEntry) -> str:
    return " ".join(filter(None, [device.manufacturer, device.model, device.name]))


def _classify(domain: str, device: dr.DeviceEntry) -> str | None:
    text = _text(device)
    if domain == DAIKIN_ONECTA:
        if _RE_DAIKIN_HEAT_PUMP.search(text):
            return HEAT_PUMP
        if _RE_DAIKIN_AIR_CONDITIONER.search(text):
            return AIR_CONDITIONER
        return None
    if domain in DOMAIN_TYPES:
        return DOMAIN_TYPES[domain]
    if domain == EBUSD or re.search(r"ebusd", text, re.I) or _RE_EBUS_MAKERS.search(device.manufacturer or ""):
        return HEAT_PUMP if _RE_EBUS_HEAT_PUMP.search(text) else None
    if domain in INVERTER_DOMAINS:
        if _RE_METER.search(text):
            return METER
        if _RE_BATTERY.search(text):
            return BATTERY
        if _RE_GATEWAY.search(text) or not device.model:
            return None
        return INVERTER
    if _RE_MICRO_INVERTER.search(text) and not _RE_GATEWAY.search(text):
        return INVERTER
    if _RE_HEAT_PUMP.search(text):
        return HEAT_PUMP
    if _RE_WALLBOX.search(text):
        return WALLBOX
    return None


def unclassified_reason(domain: str, device: dr.DeviceEntry) -> str:
    """Warum ein Gerät keinem Typ zugeordnet wurde (für die Diagnose)."""
    if domain == DAIKIN_ONECTA:
        return "daikin_model_unknown"
    if domain == EBUSD or re.search(r"ebusd", _text(device), re.I) or _RE_EBUS_MAKERS.search(device.manufacturer or ""):
        return "ebus_not_heat_pump"
    if domain in INVERTER_DOMAINS:
        return "gateway_or_no_model"
    return "no_rule_for_integration"


def _score(device: dr.DeviceEntry) -> int:
    """Welches Gerät einer Integration ist das „Hauptgerät"? (Daikin legt 7 an.)"""
    score = 0
    if device.model:
        score += 2
        if not _RE_GATEWAY.search(device.model):
            score += 2
    if device.name and re.search(r"indoor|hydro|inneneinheit", device.name, re.I):
        score += 1
    if device.name and _RE_GATEWAY.search(device.name):
        score -= 3
    return score


def _battery_capacity_kwh(hass: HomeAssistant, entities: list[er.RegistryEntry]) -> float | None:
    for ent in entities:
        if ent.domain != "sensor":
            continue
        ident = f"{ent.entity_id} {ent.original_name or ''} {ent.unique_id}"
        if not _RE_CAPACITY.search(ident):
            continue
        state = hass.states.get(ent.entity_id)
        if state is None:
            continue
        try:
            value = float(state.state)
        except ValueError:
            continue
        unit = state.attributes.get("unit_of_measurement")
        if unit == "Wh":
            return round(value / 1000, 2)
        if unit == "kWh":
            return round(value, 2)
    return None


def _norm(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def _serial(device: dr.DeviceEntry) -> str | None:
    value = _norm(getattr(device, "serial_number", None))
    return value.replace(" ", "") or None


def _device_domain(hass: HomeAssistant, device: dr.DeviceEntry) -> str | None:
    for entry_id in device_entry_ids(device):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is not None and entry.domain != DOMAIN:
            return entry.domain
    return None


def _make(device: dr.DeviceEntry, dtype: str, domain: str, manual: bool = False) -> DetectedDevice:
    return DetectedDevice(
        key=device.id,
        type=dtype,
        manufacturer=device.manufacturer,
        model=device.model,
        name=device.name_by_user or device.name,
        integration=domain,
        serial=_serial(device),
        integrations=[domain],
        manual=manual,
    )


def _duplicates(a: DetectedDevice, b: DetectedDevice) -> bool:
    """Zwei Einträge desselben Geräts? Gleicher Typ vorausgesetzt."""
    if a.type != b.type:
        return False
    if a.serial and b.serial:
        return a.serial == b.serial
    return (
        set(a.integrations).isdisjoint(b.integrations)
        and bool(_norm(a.manufacturer)) and _norm(a.manufacturer) == _norm(b.manufacturer)
        and bool(_norm(a.model)) and _norm(a.model) == _norm(b.model)
    )


def _merge(devices: list[DetectedDevice]) -> list[DetectedDevice]:
    """Doppelte Einträge zusammenführen; ein von Hand zugeordneter bleibt vorne."""
    devices = sorted(devices, key=lambda d: not d.manual)
    merged: list[DetectedDevice] = []
    for dev in devices:
        target = next((m for m in merged if _duplicates(m, dev)), None)
        if target is None:
            merged.append(dev)
            continue
        target.merge_reasons.append("serial_number" if target.serial and dev.serial else "manufacturer_model")
        target.aliases.extend(k for k in dev.keys if k not in target.keys)
        target.integrations.extend(i for i in dev.integrations if i not in target.integrations)
        target.serial = target.serial or dev.serial
        for key, value in dev.attributes.items():
            target.attributes.setdefault(key, value)  # Kennwerte zählen nur einmal
    return merged



def device_entry_ids(device: dr.DeviceEntry) -> list[str]:
    """Zugehörige Integrationseinträge; ab Home Assistant 2026.11 genau einer (config_entry_id)."""
    if hasattr(device, "config_entry_id"):
        return [device.config_entry_id] if device.config_entry_id else []
    return list(device.config_entries)


def all_devices(dev_reg: dr.DeviceRegistry) -> list[dr.DeviceEntry]:
    """Alle Geräte; ab Home Assistant 2026.11 liefert die Geräteliste die Einträge direkt."""
    devices = dev_reg.devices
    entries = list(devices)
    if entries and isinstance(entries[0], str):
        return [devices[key] for key in entries]
    return entries

def detect_devices(
    hass: HomeAssistant, manual: dict[str, list[str]] | None = None
) -> list[DetectedDevice]:
    """Energiegeräte aus der Geräteliste erkennen, ergänzt um die Zuordnung von Hand."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    manual_types: dict[str, str] = {}
    for dtype, ids in (manual or {}).items():
        if dtype in DEVICE_TYPES:
            for device_id in ids or []:
                manual_types.setdefault(device_id, dtype)

    best: dict[tuple[str, str], tuple[int, dr.DeviceEntry, str]] = {}
    for device in all_devices(dev_reg):
        if device.disabled_by or device.id in manual_types:
            continue
        for entry_id in device_entry_ids(device):
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain == DOMAIN:
                continue
            dtype = _classify(entry.domain, device)
            if dtype is None:
                continue
            group = device.id if dtype in _PER_DEVICE else entry_id
            key = (dtype, group)
            score = _score(device)
            if key not in best or score > best[key][0]:
                best[key] = (score, device, entry.domain)

    found = [_make(device, dtype, domain) for (dtype, _), (_, device, domain) in best.items()]
    for device_id, dtype in manual_types.items():
        device = dev_reg.async_get(device_id)
        if device is None or device.disabled_by:
            continue
        found.append(_make(device, dtype, _device_domain(hass, device) or "manual", manual=True))

    result = _merge(found)
    for dev in result:
        if dev.type == BATTERY and "capacityKwh" not in dev.attributes:
            for device_id in [dev.key, *dev.aliases]:
                capacity = _battery_capacity_kwh(hass, er.async_entries_for_device(ent_reg, device_id))
                if capacity:
                    dev.attributes["capacityKwh"] = capacity
                    break
    result.sort(key=lambda d: (DEVICE_TYPES.index(d.type), d.name or ""))
    return result


# --- Angaben aus dem Freigabe-Dialog ----------------------------------------

OPT_REPORT = "report_profile"
OPT_DEVICES = "devices"
OPT_MANUAL = "manual_devices"
OPT_PV_KWP = "pv_kwp"
OPT_BATTERY_KWH = "battery_kwh"
OPT_HEAT_PUMP_KW = "heat_pump_kw"
OPT_WALLBOX_KW = "wallbox_kw"
OPT_HAS_EV = "has_ev"
OPT_SUPPLIER = "supplier"
OPT_SUPPLY_PRODUCT = "supply_product"
OPT_SUPPLY_TARIFF = "supply_tariff_type"
OPT_BUYER = "feed_in_buyer"
OPT_FEED_IN_PRODUCT = "feed_in_product"
OPT_FEED_IN_TARIFF = "feed_in_tariff_type"
OPT_NOTES = "notes"
OPT_CONSENT_AT = "profile_consent_at"
OPT_CONSENT_PURPOSE = "profile_consent_purpose"
# Dritte Freigabe (ab 0.4.0), unabhängig vom Haushaltsprofil: siehe meine_angaben.py
OPT_MEINE_ANGABEN = "meine_angaben"

TARIFF_TYPES = ["fixed", "indexed", "dynamic", "other", "unknown"]


def selected_devices(hass: HomeAssistant, options: dict[str, Any]) -> list[DetectedDevice]:
    """Die gewählten Geräte; von Hand zugeordnete zählen immer als gewählt."""
    selected = set(options.get(OPT_DEVICES) or [])
    return [
        d for d in detect_devices(hass, options.get(OPT_MANUAL))
        if d.manual or d.keys & selected
    ]


def consent_purpose(options: dict[str, Any]) -> str:
    """Der Zweck, in den das Mitglied eingewilligt hat."""
    return options.get(OPT_CONSENT_PURPOSE) or (LEGACY_PURPOSE if options.get(OPT_CONSENT_AT) else PURPOSE)


def build_payload(hass: HomeAssistant, options: dict[str, Any]) -> dict[str, Any]:
    """Die Meldung an die EEG aus erkannten Geräten und Dialog-Angaben bauen."""
    devices = [d for d in selected_devices(hass, options) if d.type not in TYPES_NOT_SENT]

    def add_attr(dtype: str, key: str, value: Any) -> None:
        if value in (None, "", 0):
            return
        target = next((d for d in devices if d.type == dtype), None)
        if target is not None:
            target.attributes[key] = value
        else:
            devices.append(
                DetectedDevice(key=f"manual-{dtype}", type=dtype, manufacturer=None,
                               model=None, name=None, integration="manual",
                               attributes={key: value})
            )

    add_attr(INVERTER, "pvPowerKwp", options.get(OPT_PV_KWP))
    add_attr(BATTERY, "capacityKwh", options.get(OPT_BATTERY_KWH))
    add_attr(HEAT_PUMP, "powerKw", options.get(OPT_HEAT_PUMP_KW))
    add_attr(WALLBOX, "chargingPowerKw", options.get(OPT_WALLBOX_KW))
    if options.get(OPT_HAS_EV) and not any(d.type == EV for d in devices):
        devices.append(DetectedDevice(key="manual-ev", type=EV, manufacturer=None, model=None,
                                      name=None, integration="manual"))

    def contract(party_key: str, product_key: str, tariff_key: str) -> dict[str, Any] | None:
        party = (options.get(party_key) or "").strip()
        product = (options.get(product_key) or "").strip()
        tariff = options.get(tariff_key) or "unknown"
        if not party and not product:
            return None
        return {"company": party or None, "product": product or None, "tariffType": tariff}

    return {
        "pluginVersion": VERSION,
        "consentAt": options.get(OPT_CONSENT_AT),
        "purpose": consent_purpose(options),
        "devices": [d.as_payload() for d in devices],
        "supply": contract(OPT_SUPPLIER, OPT_SUPPLY_PRODUCT, OPT_SUPPLY_TARIFF),
        "feedIn": contract(OPT_BUYER, OPT_FEED_IN_PRODUCT, OPT_FEED_IN_TARIFF),
        "notes": (options.get(OPT_NOTES) or "").strip() or None,
    }


# Nach einem Fehler etwa eine Stunde später erneut melden statt erst am nächsten Tag.
RETRY_SECONDS = 3600


class ProfileReporter:
    """Meldet das Profil bzw. löscht es wieder, wenn die Freigabe entzogen wird."""

    def __init__(self, hass: HomeAssistant, client: GruenLichtClient, entry: ConfigEntry) -> None:
        self.hass = hass
        self.client = client
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.profile")
        self.reported_at: str | None = None
        self.result: ReportResult | None = None
        self.retry_in: float | None = None  # Sekunden bis zum nächsten Versuch, wenn nötig

    async def async_load(self) -> dict[str, Any]:
        data = await self._store.async_load() or {}
        self.reported_at = data.get("reported_at")
        self.result = ReportResult.from_dict(data.get("result"))
        return data

    async def _async_record(self, data: dict[str, Any], result: ReportResult, content: Any = None) -> None:
        """Ergebnis speichern; Meldung in Home Assistant nur bei neuem Ergebnis oder Inhalt."""
        self.result = result
        sig = signature(result, content)
        if result.status != FAILED and sig != data.get("signature"):
            notify(self.hass, self.entry, KIND_PROFILE, result)
            data["signature"] = sig
        data["result"] = result.as_dict()
        data["reported_at"] = self.reported_at
        await self._store.async_save(data)

    async def async_sync(self) -> None:
        data = await self.async_load()
        self.retry_in = None
        if self.entry.options.get(OPT_REPORT):
            payload = build_payload(self.hass, dict(self.entry.options))
            try:
                await self.client.put_home_profile(payload)
            except GruenLichtAuthError:
                raise
            except GruenLichtRejected as err:
                _LOGGER.warning("Haushaltsprofil von der EEG abgelehnt: %s", err.reason)
                await self._async_record(data, ReportResult(REJECTED, reason=err.reason), payload)
                return
            except GruenLichtError as err:
                self.retry_in = getattr(err, "retry_after", None) or RETRY_SECONDS
                await self._async_record(data, ReportResult(FAILED, reason=str(err)), payload)
                raise
            self.reported_at = dt_util.utcnow().isoformat()
            await self._async_record(data, ReportResult(ACCEPTED), payload)
            _LOGGER.info("Haushaltsprofil an die EEG gemeldet (%d Geräte)", len(payload["devices"]))
        elif data.get("reported_at"):
            await self.client.delete_home_profile()
            self.reported_at = None
            await self._async_record(data, ReportResult(WITHDRAWN))
            _LOGGER.info("Freigabe entzogen: Haushaltsprofil bei der EEG gelöscht")

    async def async_remove(self) -> None:
        """Beim Entfernen der Integration: Profil löschen (vor dem Abmelden)."""
        data = await self._store.async_load() or {}
        if data.get("reported_at"):
            try:
                await self.client.delete_home_profile()
            except GruenLichtError:
                _LOGGER.info("Haushaltsprofil konnte nicht gelöscht werden")
        await self._store.async_remove()
