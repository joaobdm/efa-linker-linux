"""Shared application translations, independent of Qt."""

from functools import lru_cache
import json
from pathlib import Path


LANGUAGES = ("en", "pt-BR")
_language = "en"


@lru_cache(maxsize=1)
def portuguese_catalog():
    path = Path(__file__).with_name("locales") / "pt-BR.json"
    return json.loads(path.read_text(encoding="utf-8"))


def set_language(language):
    global _language
    _language = language if language in LANGUAGES else "en"


def tr(message, *values):
    if _language == "pt-BR":
        message = portuguese_catalog().get(message, message)
    return message.format(*values) if values else message
