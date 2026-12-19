"""Regenerate custom_components/valetudo_rest/errors.py from a Valetudo checkout.

Usage: python scripts/generate_error_messages.py /path/to/Valetudo

Collects the fixed English robot error messages of every Valetudo robot backend
(the MAP_ERROR_CODE functions and the Viomi ERROR_MAP), gives each a translation key,
writes errors.py and adds the English texts to strings.json and translations/en.json.
Texts for new keys in the other languages are added by hand to translations/<lang>.json
(tests/test_translations.py fails until every language has every key).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "valetudo_rest"
# Valetudo messages with a code in them; errors.py maps these by prefix
DYNAMIC = {"Internal error": "internal_error", "Unknown error": "unknown"}
FIXED = {"No error": "none"}


def slug(message: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", message.lower()).strip("_")
    return key[:60].rstrip("_")


def collect(valetudo: Path) -> dict[str, list[str]]:
    """message -> vendors that use it."""
    found: dict[str, set[str]] = {}
    robots = valetudo / "backend" / "lib" / "robots"
    patterns = (re.compile(r'parameters\.message = "([^"]+)"'), re.compile(r'\bdesc: "([^"]+)"'))
    for file in sorted(robots.glob("*/*.js")):
        text = file.read_text(encoding="utf-8")
        if "ValetudoRobotError" not in text:
            continue
        for pattern in patterns:
            for message in pattern.findall(text):
                found.setdefault(message, set()).add(file.parent.name)
    return {m: sorted(v) for m, v in sorted(found.items(), key=lambda i: slug(i[0]))}


def main() -> None:
    messages = collect(Path(sys.argv[1]))
    keys: dict[str, str] = {}
    lines = []
    for message, vendors in messages.items():
        key = FIXED.get(message) or slug(message)
        keys[message] = key
        lines.append(f"    {json.dumps(message, ensure_ascii=False)}: {json.dumps(key)},  # {', '.join(vendors)}")
    out = COMPONENT / "errors.py"
    out.write_text(
        out.read_text(encoding="utf-8").split("ERROR_KEYS: dict[str, str] = {")[0]
        + "ERROR_KEYS: dict[str, str] = {\n"
        + "\n".join(lines)
        + "\n}\n"
        + out.read_text(encoding="utf-8").split("\n}\n", 1)[1],
        encoding="utf-8",
    )
    english = {key: message for message, key in keys.items() if key not in FIXED.values()}
    for name in ("strings.json", "translations/en.json"):
        path = COMPONENT / name
        data = json.loads(path.read_text(encoding="utf-8"))
        state = data["entity"]["sensor"]["error"]["state"]
        for key, message in english.items():
            state.setdefault(key, message)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(keys)} messages, {len(set(keys.values()))} keys")
    for path in sorted((COMPONENT / "translations").glob("*.json")):
        if path.stem == "en":
            continue
        states = json.loads(path.read_text(encoding="utf-8"))["entity"]["sensor"]["error"]["state"]
        if missing := sorted(set(english) - set(states)):
            print(f"missing in {path.name}: {missing}")


if __name__ == "__main__":
    main()
