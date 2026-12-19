"""Every name and every value the integration shows has an English and a German text."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations

from custom_components.valetudo_rest.const import DOMAIN, FAN_ICONS, MODE_ICONS, WATER_ICONS
from custom_components.valetudo_rest.errors import ERROR_KEYS, ERROR_OPTIONS
from custom_components.valetudo_rest.quirks import QUIRK_KEYS

from .conftest import eid
from .fake_valetudo import QUIRK_UNKNOWN

BASE = Path(__file__).parent.parent / "custom_components" / DOMAIN
FILES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((BASE / "translations").glob("*.json"))}
LANGS = {lang: data["entity"] for lang, data in FILES.items()}


def _leaves(d: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in d.items():
        out |= _leaves(v, f"{prefix}{k}.") if isinstance(v, dict) else {prefix + k: v}
    return out


def test_every_language_has_every_key() -> None:
    assert json.loads((BASE / "strings.json").read_text()) == FILES["en"]
    assert {"en", "de", "fr", "es", "it", "nl", "pl", "pt", "pt-BR", "sv", "da", "nb", "cs", "ru", "uk", "zh-Hans", "ja"} <= set(FILES)
    english = _leaves(FILES["en"])
    for lang, data in FILES.items():
        texts = _leaves(data)
        assert set(texts) == set(english), lang
        for key, text in texts.items():
            assert text.strip(), (lang, key)
            # placeholders like {name} must survive the translation
            assert set(re.findall(r"\{\w+\}", text)) == set(re.findall(r"\{\w+\}", english[key])), (lang, key)


def test_every_error_message_is_translated() -> None:
    for lang, entity in LANGS.items():
        error = entity["sensor"]["error"]
        assert set(error["state"]) == set(ERROR_OPTIONS), lang
        assert all(error["state"].values()), lang
        for attr in ("severity_kind", "severity_level", "subsystem"):
            assert error["state_attributes"][attr]["state"], (lang, attr)
    # the English texts are Valetudo's own messages
    english = LANGS["en"]["sensor"]["error"]["state"]
    assert all(english[key] == message for message, key in ERROR_KEYS.items() if key != "none")


def test_every_known_quirk_is_translated() -> None:
    for key in set(QUIRK_KEYS.values()):
        for lang, entity in LANGS.items():
            assert entity["select"][f"quirk_{key}"]["name"], (lang, key)
            assert entity["select"][f"quirk_{key}"]["state"], (lang, key)


async def test_every_entity_name_and_value_is_translated(hass: HomeAssistant, setup_entry) -> None:
    registry = er.async_get(hass)
    untranslated = []
    for entry in er.async_entries_for_config_entry(registry, setup_entry.entry_id):
        entity = hass.data["entity_components"][entry.domain].get_entity(entry.entity_id)
        if entity is None:  # disabled by default
            continue
        key = entity.translation_key
        if key is None:
            untranslated.append(entry.unique_id)
            continue
        for lang, texts in LANGS.items():
            block = texts[entry.domain][key]
            if entry.domain != "vacuum":
                assert block.get("name"), (lang, entry.entity_id)
            values: list[str] = []
            if entry.domain == "select":
                values = list(entity.options)
            elif entry.domain == "sensor" and entity.device_class == SensorDeviceClass.ENUM:
                values = list(entity.options)
            elif entry.domain == "vacuum":
                values = list(entity.fan_speed_list or [])
                block = block["state_attributes"]["fan_speed"]
            elif entry.domain == "event":
                values = list(entity.event_types)
                block = block["state_attributes"]["event_type"]
            if entry.domain == "select" and key == "room":
                continue  # the robot's room names
            missing = [v for v in values if v not in block.get("state", {})]
            assert not missing, (lang, entry.entity_id, missing)
    # only what a newer Valetudo adds keeps the robot's English text
    assert untranslated == [f"FakeRobot123_quirk_{QUIRK_UNKNOWN}"]


@pytest.mark.parametrize(("lang", "fan", "quirk", "flag_none"), [
    ("en", "Fan speed", "Carpet mode sensitivity", "None"),
    ("de", "Saugstufe", "Empfindlichkeit der Teppicherkennung", "Keiner"),
    ("fr", "Vitesse d'aspiration", "Sensibilité du mode tapis", "Aucun"),
    ("zh-Hans", "吸力", "地毯模式灵敏度", "无"),
])
async def test_home_assistant_loads_the_translations(hass: HomeAssistant, setup_entry, lang, fan, quirk, flag_none) -> None:
    texts = await async_get_translations(hass, lang, "entity", {DOMAIN})
    prefix = f"component.{DOMAIN}.entity"
    assert texts[f"{prefix}.select.fan_speed.name"] == fan
    assert texts[f"{prefix}.select.quirk_carpet_mode_sensitivity.name"] == quirk
    assert texts[f"{prefix}.sensor.status_flag.state.none"] == flag_none
    assert hass.states.get(eid(hass, "sensor", "status_flag")).state == "none"
    error = {"en": "Main brush jammed", "de": "Hauptbürste blockiert", "fr": "Brosse principale bloquée", "zh-Hans": "主刷卡住"}[lang]
    assert texts[f"{prefix}.sensor.error.state.main_brush_jammed"] == error


# ------------------------------------------------------------------ icons.json
ICONS = json.loads((BASE / "icons.json").read_text(encoding="utf-8"))
ICON_RE = re.compile(r"^mdi:[a-z0-9-]+$")  # hassfest: icons.json takes only mdi icons


def _icon_values(d: dict) -> list[str]:
    return [x for v in d.values() for x in (_icon_values(v) if isinstance(v, dict) else [v])]


def test_icons_are_valid_and_translated() -> None:
    """Every icon key is a translation key, every icon a known mdi/valetudo name, every service has one."""
    strings = json.loads((BASE / "strings.json").read_text(encoding="utf-8"))
    for platform, keys in ICONS["entity"].items():
        for key in keys:
            assert key in strings["entity"][platform], f"icons.json {platform}.{key} has no translation"
    for icon in _icon_values(ICONS):
        assert ICON_RE.match(icon), icon
    # the preset selects' own Valetudo icons are shipped in res/icons.js
    shipped = set(re.findall(r'^    "([a-z0-9-]+)": \{', (BASE / "res" / "icons.js").read_text(), re.M))
    for icon in (*FAN_ICONS.values(), *WATER_ICONS.values(), *MODE_ICONS.values()):
        assert icon.removeprefix("valetudo:") in shipped, icon
    assert set(ICONS["services"]) == set(strings["services"])


async def test_icons_come_from_icons_json(hass: HomeAssistant, setup_entry) -> None:
    """Only entities icons.json does not cover (named by the robot, or newer than the integration) set their own icon."""
    entries = er.async_entries_for_config_entry(er.async_get(hass), setup_entry.entry_id)
    for entry in entries:
        if entry.original_icon and not entry.original_icon.startswith("valetudo:"):
            assert entry.translation_key not in ICONS["entity"].get(entry.domain, {}), entry.entity_id
    with_icon = [e for e in entries if e.translation_key in ICONS["entity"].get(e.domain, {})]
    assert len(with_icon) > 30


def test_every_raised_error_has_a_text() -> None:
    """Errors raised to the user are translated: every key in the code has a text, and every text is used."""
    code = "\n".join(p.read_text(encoding="utf-8") for p in BASE.glob("*.py"))
    raised = set(re.findall(r'translation_domain=DOMAIN,\s*translation_key="(\w+)"', code))
    assert raised == set(FILES["en"]["exceptions"])
    assert not re.search(r"raise (HomeAssistantError|ServiceValidationError)\(f?\"", code), "untranslated error"
