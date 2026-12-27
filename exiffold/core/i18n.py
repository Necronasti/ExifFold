"""Tiny JSON-based translation catalog."""

from __future__ import annotations

import json
from pathlib import Path

# Preferred order in the language dropdown (matches the other apps' lists).
LANGUAGE_ORDER = ("en", "pl", "de", "es", "fr", "ru", "zh")


class I18n:
    """Loads ``locales/*.json`` and provides ``t(key, **kwargs)``.

    English is the reference catalog and the fallback for missing keys.
    Any additional ``*.json`` file dropped into the locales folder is picked
    up automatically and shown in the language dropdown.
    """

    def __init__(self, locales_path: Path | str, language: str = "en"):
        self.locales_path = Path(locales_path)
        self._catalogs: dict[str, dict[str, str]] = {}
        for path in sorted(self.locales_path.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                self._catalogs[path.stem] = {
                    str(k): str(v) for k, v in data.items() if isinstance(v, str)
                }
        names = list(self._catalogs)
        names.sort(
            key=lambda code: (
                LANGUAGE_ORDER.index(code) if code in LANGUAGE_ORDER else len(LANGUAGE_ORDER),
                code,
            )
        )
        self.available: list[str] = names
        self.language = "en"
        self.set_language(language)

    def set_language(self, language: str) -> None:
        if language in self._catalogs:
            self.language = language
        elif "en" in self._catalogs:
            self.language = "en"
        elif self.available:
            self.language = self.available[0]
        else:
            self.language = "en"

    def t(self, key: str, **kwargs) -> str:
        text = self._catalogs.get(self.language, {}).get(key)
        if text is None:
            text = self._catalogs.get("en", {}).get(key)
        if text is None:
            text = key
        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return text
        return text

    def language_name(self, code: str) -> str:
        name = self._catalogs.get(code, {}).get("language.name")
        return name or code
