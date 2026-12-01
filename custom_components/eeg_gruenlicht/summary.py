"""Letzter Schritt des Freigabe-Dialogs: „Das wird übertragen“, gegliedert nach Ziel.

Jede Freigabe hat ein Ziel-Etikett. Die Zusammenfassung zeigt je Ziel, was
nach dem Speichern übertragen wird, und weist auf fehlende Zahlen hin.
Ein späteres Ziel (zum Beispiel eine Prognose der EEG) kommt als weiterer
Eintrag in TARGETS und als weiterer Abschnitt dazu.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_FORECAST, CONF_IMPORT_ENERGY
from .grid import OPT_GRID, OPT_GRID_EXPORT, OPT_GRID_IMPORT, grid_available, sensor_ids
from .live import OPT_LIVE, OPT_LIVE_KWP, OPT_LIVE_SENSOR
from .meine_angaben import build_fields
from .profile import (
    OPT_MEINE_ANGABEN,
    OPT_REPORT,
    PURPOSE,
    TYPES_NOT_SENT,
    build_payload,
    consent_purpose,
    selected_devices,
)

# Ziel-Etiketten der Freigaben (Reihenfolge = Reihenfolge in der Zusammenfassung)
TARGET_MEINE_ANGABEN = "meine_angaben"
TARGET_ADMINISTRATION = "administration"
TARGET_FORECAST = "forecast"
TARGET_RECEIVE = "receive"

TARGETS = {
    "de": {
        TARGET_MEINE_ANGABEN: "Meine Angaben",
        TARGET_ADMINISTRATION: "für die EEG-Verwaltung",
        TARGET_FORECAST: "EEG-Prognose",
        TARGET_RECEIVE: "nur Empfang",
    },
    "en": {
        TARGET_MEINE_ANGABEN: "Meine Angaben",
        TARGET_ADMINISTRATION: "for the community administration",
        TARGET_FORECAST: "community forecast",
        TARGET_RECEIVE: "receive only",
    },
}

TYPE_LABELS = {
    "de": {"inverter": "Wechselrichter", "battery": "Batteriespeicher", "heat_pump": "Wärmepumpe",
           "wallbox": "Wallbox", "electric_vehicle": "E-Auto", "meter": "Zähler",
           "air_conditioner": "Klimaanlage"},
    "en": {"inverter": "Inverter", "battery": "Battery", "heat_pump": "Heat pump",
           "wallbox": "Wallbox", "electric_vehicle": "Electric vehicle", "meter": "Meter",
           "air_conditioner": "Air conditioner"},
}

# Dieselben Texte wie in der Auswahl (translations, selector.tariff_type), in der App und im Katalog der API.
_TARIFFS = {
    "de": {"fixed": "Fixpreis", "indexed": "Floater (monatlicher Index)",
           "dynamic": "Dynamisch (Stunden- oder Viertelstundenpreis)", "other": "Anderes Modell",
           "unknown": "Weiß ich nicht"},
    "en": {"fixed": "Fixed price", "indexed": "Floater (monthly index)",
           "dynamic": "Dynamic (hourly or quarter-hourly price)", "other": "Other model",
           "unknown": "I don't know"},
}

_ATTR_UNITS = {"pvPowerKwp": "kWp", "capacityKwh": "kWh", "powerKw": "kW", "chargingPowerKw": "kW"}

_T = {
    "de": {
        "yes": "ja",
        "pv": "PV-Anlage", "battery": "Batteriespeicher", "heat_pump": "Wärmepumpe", "ev": "E-Auto",
        "wallbox": "Ladeleistung der Wallbox",
        "missing": "{what} ohne {number}: In „Meine Angaben“ steht nur „ja“.",
        "power": "Leistung", "capacity": "Kapazität", "charging": "Ladeleistung",
        "ma_none": "Nichts: Home Assistant kennt dafür noch kein Gerät und keine Angabe.",
        "ma_end": "Die Freigabe endet. Die Angaben bleiben in „Meine Angaben“ stehen und werden nicht mehr aktualisiert.",
        "ma_off": "Aus: Es wird nichts eingetragen.",
        "status": "Statusmeldung: Version der Integration und welche Freigaben eingeschaltet sind",
        "profile": "Haushaltsprofil:",
        "no_devices": "keine Geräte",
        "not_sent": "{label}: erkannt, wird derzeit nicht übertragen",
        "supply": "Strombezug", "feed_in": "Einspeisung", "notes": "Weitere Geräte oder Anmerkungen: übernommen",
        "meta": "dazu der Zeitpunkt deiner Freigabe, die Version der Integration und der Zweck",
        "profile_end": "Das Haushaltsprofil wird bei der EEG gelöscht.",
        "profile_off": "Haushaltsprofil: aus",
        "import_on": "Viertelstunden- und Tageswerte: Home Assistant holt sie von der EEG, dafür wird nichts gesendet.",
        "import_off": "Viertelstunden- und Tageswerte: aus",
        "forecast_on": "Überschuss-Vorschau: Home Assistant holt sie alle 15 Minuten; sie enthält nur Summen der ganzen Gemeinschaft.",
        "forecast_off": "Überschuss-Vorschau: aus",
        "live_on": "Live-Erzeugung: je Viertelstunde der Mittelwert der Leistung aus „{sensor}“, dazu {kwp} kWp und der Zeitpunkt deiner Einwilligung. Kein Verbrauch, keine Werte von vor deiner Einwilligung.",
        "live_end": "Die Freigabe endet. Die EEG löscht die übermittelten Werte.",
        "live_off": "Live-Erzeugung: aus",
        "grid_on": "Live-Netzbezug: je Viertelstunde der Netzbezug aus {imp}{exp} in kW, getrennt und nicht saldiert, dazu der Zeitpunkt deiner Einwilligung. Keine Werte von vor deiner Einwilligung.",
        "grid_export": " und die Netzeinspeisung aus {exp}",
        "grid_end": "Die Freigabe „Live-Netzbezug teilen“ endet. Die EEG löscht die übermittelten Werte.",
        "grid_off": "Live-Netzbezug: aus",
        "purpose_new": "Der Zweck des Haushaltsprofils ist erweitert: {purpose}. Mit **Submit** willigst du in den erweiterten Zweck ein.",
        "save": "Mit **Submit** speicherst du die Freigaben.",
    },
    "en": {
        "yes": "yes",
        "pv": "PV system", "battery": "Battery", "heat_pump": "Heat pump", "ev": "Electric vehicle",
        "wallbox": "Wallbox charging power",
        "missing": "{what} without {number}: “Meine Angaben” will only say “yes”.",
        "power": "power", "capacity": "capacity", "charging": "charging power",
        "ma_none": "Nothing: Home Assistant knows no device or value for it yet.",
        "ma_end": "The consent ends. The values stay in “Meine Angaben” and are no longer updated.",
        "ma_off": "Off: nothing is entered.",
        "status": "Status report: integration version and which consents are enabled",
        "profile": "Household profile:",
        "no_devices": "no devices",
        "not_sent": "{label}: detected, currently not transmitted",
        "supply": "Electricity supply", "feed_in": "Feed-in", "notes": "Other devices or notes: included",
        "meta": "plus the time of your consent, the integration version and the purpose",
        "profile_end": "The household profile is deleted at the energy community.",
        "profile_off": "Household profile: off",
        "import_on": "Quarter-hour and daily values: Home Assistant fetches them from the energy community and sends nothing for it.",
        "import_off": "Quarter-hour and daily values: off",
        "forecast_on": "Surplus preview: Home Assistant fetches it every 15 minutes; it only contains totals of the whole community.",
        "forecast_off": "Surplus preview: off",
        "live_on": "Live generation: per quarter hour the average power of “{sensor}”, plus {kwp} kWp and the time of your consent. No consumption, no values from before your consent.",
        "live_end": "The consent ends. The energy community deletes the transmitted values.",
        "live_off": "Live generation: off",
        "grid_on": "Live grid import: per quarter hour the grid import from {imp}{exp} in kW, separately and not netted, plus the time of your consent. No values from before your consent.",
        "grid_export": " and the grid export from {exp}",
        "grid_end": "The consent “Share live grid import” ends. The energy community deletes the transmitted values.",
        "grid_off": "Live grid import: off",
        "purpose_new": "The purpose of the household profile has been extended: {purpose}. Select **Submit** to consent to the extended purpose.",
        "save": "Select **Submit** to save the consents.",
    },
}


def language(hass: HomeAssistant) -> str:
    return "de" if (hass.config.language or "").startswith("de") else "en"


def _num(value: Any, lang: str) -> str:
    text = f"{float(value):g}"
    return text.replace(".", ",") if lang == "de" else text


def device_label(device, lang: str) -> str:
    text = f"{TYPE_LABELS[lang][device.type]}: {device.label}"
    if len(device.integrations) > 1:
        text += f" ({', '.join(device.integrations)})"
    return text


def _meine_angaben(hass: HomeAssistant, options: dict[str, Any], previous: dict[str, Any], lang: str) -> list[str]:
    t = _T[lang]
    if not options.get(OPT_MEINE_ANGABEN):
        return [t["ma_end"] if previous.get(OPT_MEINE_ANGABEN) else t["ma_off"]]
    fields = build_fields(hass, options)
    if not fields:
        return [t["ma_none"]]
    lines: list[str] = []
    hints: list[str] = []
    for flag, number_key, unit, what, number in (
        ("pv_system", "pv_kwp", "kWp", t["pv"], t["power"]),
        ("battery_storage", "battery_kwh", "kWh", t["battery"], t["capacity"]),
        ("heat_pump", "heat_pump_kw", "kW", t["heat_pump"], t["power"]),
        ("electric_vehicle", "wallbox_kw", "kW", t["ev"], t["charging"]),
    ):
        if not fields.get(flag):
            continue
        if number_key in fields:
            lines.append(f"{what}: {t['yes']}, {_num(fields[number_key], lang)} {unit}")
        else:
            lines.append(f"{what}: {t['yes']}")
            hints.append("⚠ " + t["missing"].format(what=what, number=number))
    return lines + hints


def _administration(hass: HomeAssistant, options: dict[str, Any], previous: dict[str, Any], lang: str) -> list[str]:
    t = _T[lang]
    lines = [t["status"]]
    if not options.get(OPT_REPORT):
        lines.append(t["profile_end"] if previous.get(OPT_REPORT) else t["profile_off"])
        return lines
    payload = build_payload(hass, options)
    if previous.get(OPT_REPORT) and consent_purpose(previous) != PURPOSE:
        lines.append(t["purpose_new"].format(purpose=PURPOSE))
    lines.append(t["profile"])
    sub: list[str] = []
    for dev in payload["devices"]:
        label = " ".join(p for p in (dev["manufacturer"], dev["model"]) if p)
        text = TYPE_LABELS[lang][dev["type"]] + (f": {label}" if label else "")
        values = [f"{_num(v, lang)} {_ATTR_UNITS[k]}" for k, v in dev["attributes"].items() if k in _ATTR_UNITS]
        if values:
            text += f" ({', '.join(values)})"
        sub.append(text)
    if not payload["devices"]:
        sub.append(t["no_devices"])
    for dev in selected_devices(hass, options):
        if dev.type in TYPES_NOT_SENT:
            sub.append(t["not_sent"].format(label=device_label(dev, lang)))
    for key, title in (("supply", t["supply"]), ("feedIn", t["feed_in"])):
        contract = payload[key]
        if contract:
            parts = [p for p in (contract["company"], contract["product"]) if p]
            parts.append(_TARIFFS[lang].get(contract["tariffType"], contract["tariffType"]))
            sub.append(f"{title}: {', '.join(parts)}")
    if payload["notes"]:
        sub.append(t["notes"])
    sub.append(t["meta"])
    return lines + [f"  - {s}" for s in sub]


def _name(hass: HomeAssistant, entity_id: str | None) -> str:
    state = hass.states.get(entity_id or "")
    return state.name if state else (entity_id or "")


def entity_names(hass: HomeAssistant, entity_ids: list[str], lang: str) -> str:
    """„A“, „B“ und „C“ bzw. “A”, “B” and “C”."""
    quoted = [f"„{_name(hass, e)}“" if lang == "de" else f"“{_name(hass, e)}”" for e in entity_ids]
    if len(quoted) <= 1:
        return "".join(quoted)
    return ", ".join(quoted[:-1]) + (" und " if lang == "de" else " and ") + quoted[-1]


def _live(hass: HomeAssistant, options: dict[str, Any], previous: dict[str, Any], lang: str) -> list[str]:
    t = _T[lang]
    lines: list[str] = []
    if not options.get(OPT_LIVE):
        lines.append(t["live_end"] if previous.get(OPT_LIVE) else t["live_off"])
    else:
        lines.append(t["live_on"].format(sensor=_name(hass, options.get(OPT_LIVE_SENSOR)),
                                         kwp=_num(options.get(OPT_LIVE_KWP) or 0, lang)))
    if not options.get(OPT_GRID):
        if previous.get(OPT_GRID):
            lines.append(t["grid_end"])
        elif grid_available():
            lines.append(t["grid_off"])
    else:
        exports = sensor_ids(options.get(OPT_GRID_EXPORT))
        exp = t["grid_export"].format(exp=entity_names(hass, exports, lang)) if exports else ""
        lines.append(t["grid_on"].format(imp=entity_names(hass, sensor_ids(options.get(OPT_GRID_IMPORT)), lang), exp=exp))
    return lines


def _receive(options: dict[str, Any], lang: str) -> list[str]:
    t = _T[lang]
    return [
        t["import_on"] if options.get(CONF_IMPORT_ENERGY, True) else t["import_off"],
        t["forecast_on"] if options.get(CONF_FORECAST, False) else t["forecast_off"],
    ]


def build_summary(hass: HomeAssistant, options: dict[str, Any], previous: dict[str, Any]) -> str:
    """Markdown für den Schritt „Das wird übertragen“."""
    lang = language(hass)
    sections = (
        (TARGET_MEINE_ANGABEN, _meine_angaben(hass, options, previous, lang)),
        (TARGET_ADMINISTRATION, _administration(hass, options, previous, lang)),
        (TARGET_FORECAST, _live(hass, options, previous, lang)),
        (TARGET_RECEIVE, _receive(options, lang)),
    )
    out: list[str] = []
    for target, lines in sections:
        out.append(f"**{TARGETS[lang][target]}**")
        out.extend(line if line.startswith("  - ") else f"- {line}" for line in lines)
        out.append("")
    out.append(_T[lang]["save"])
    return "\n".join(out)
