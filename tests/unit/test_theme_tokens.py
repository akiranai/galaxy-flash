"""The look is copied from the house style (docs/design/moonlit-tokens.json). This keeps
Theme.qml from drifting away from that copy."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
# house token → the name it has in Theme.qml
NAMES = {
    "--bg": "bg", "--bg-glow": "bgGlow", "--bg-glow-2": "bgGlow2", "--panel": "panel",
    "--text": "text", "--muted": "muted", "--label": "label", "--text-soft": "textSoft",
    "--accent": "accent", "--accent-text": "accentText", "--on-accent": "accentInk",
    "--c2": "c2", "--c3": "good", "--c3-text": "goodText", "--c4": "rose",
    "--warn": "warn", "--alarm": "alarm",
}


def test_theme_colours_match_the_house_tokens():
    tokens = json.loads((ROOT / "docs/design/moonlit-tokens.json").read_text())
    theme = (ROOT / "galaxy_flash/qml/Theme.qml").read_text()
    for token, name in NAMES.items():
        found = re.search(rf'readonly property color {name}: "(#[0-9A-Fa-f]{{6}})"', theme)
        assert found, f"{name} is missing from Theme.qml"
        assert found.group(1).lower() == tokens[token].lower(), f"{name} differs from {token}"
