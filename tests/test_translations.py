"""Checks on the translation files, which people edit by hand."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import pytest

from custom_components.lumo_conversation import const
from homeassistant.generated.languages import LANGUAGES

TRANSLATIONS = Path(const.__file__).parent / "translations"
OTHERS = sorted(path.stem for path in TRANSLATIONS.glob("*.json") if path.stem != "en")


def _texts(language: str) -> dict[str, str]:
    """Return the texts of a language by their dotted key."""

    def flatten(tree: dict[str, Any], prefix: str = "") -> dict[str, str]:
        flat: dict[str, str] = {}
        for name, value in tree.items():
            key = f"{prefix}.{name}" if prefix else name
            if isinstance(value, dict):
                flat.update(flatten(value, key))
            else:
                flat[key] = value
        return flat

    return flatten(json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8")))


def test_there_are_translations() -> None:
    """The other tests have something to check."""
    assert OTHERS


@pytest.mark.parametrize("language", OTHERS)
def test_translation_matches_english(language: str) -> None:
    """A translation has the texts of en.json, each with the same placeholders."""
    # Home Assistant only loads a file named after one of its languages.
    assert language in LANGUAGES

    english = _texts("en")
    translated = _texts(language)
    assert set(translated) == set(english)

    for key, text in english.items():
        assert isinstance(translated[key], str), key
        assert translated[key].strip(), key
        # A placeholder that is missing or misspelled breaks the text.
        assert sorted(re.findall(r"{\w+}", translated[key])) == sorted(
            re.findall(r"{\w+}", text)
        ), key
