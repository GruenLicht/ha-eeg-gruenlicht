"""Die Arten der Tarife heißen in Auswahl und Zusammenfassung gleich (wie in App und Katalog der API)."""

import json
from pathlib import Path

from custom_components.eeg_gruenlicht.profile import TARIFF_TYPES
from custom_components.eeg_gruenlicht.summary import _TARIFFS

ROOT = Path(__file__).parents[1] / "custom_components" / "eeg_gruenlicht"
EXPECTED_DE = {
    "fixed": "Fixpreis",
    "indexed": "Floater (monatlicher Index)",
    "dynamic": "Dynamisch (Stunden- oder Viertelstundenpreis)",
    "other": "Anderes Modell",
    "unknown": "Weiß ich nicht",
}


def _selector(name: str) -> dict[str, str]:
    data = json.loads((ROOT / name).read_text(encoding="utf-8"))
    return data["selector"]["tariff_type"]["options"]


def test_german_labels_match_the_agreed_texts() -> None:
    assert _selector("translations/de.json") == EXPECTED_DE
    assert _TARIFFS["de"] == EXPECTED_DE


def test_selector_and_summary_use_the_same_labels() -> None:
    for lang in ("de", "en"):
        assert _selector(f"translations/{lang}.json") == _TARIFFS[lang]
        assert list(_TARIFFS[lang]) == TARIFF_TYPES
    assert _selector("strings.json") == _selector("translations/en.json")
