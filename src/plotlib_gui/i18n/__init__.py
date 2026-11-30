"""Load PlotLib GUI message files before creating any widgets."""

import json
from collections.abc import Iterable
from functools import cache
from importlib.resources import files

DEFAULT_LANGUAGE = "zh-CN"
LANGUAGES = (DEFAULT_LANGUAGE, "en")
_language = DEFAULT_LANGUAGE


@cache
def _catalog(language: str) -> dict[str, str]:
    resource = files(__package__).joinpath("messages", f"{language}.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def set_language(language: str) -> None:
    """Select the language for widgets created from now on."""
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported GUI language: {language!r}")
    _catalog(language)
    global _language
    _language = language


def ui_text(key: str, /, **values: object) -> str:
    """Look up one message, falling back to the Chinese catalog."""
    message = _catalog(_language).get(key)
    if message is None:
        message = _catalog(DEFAULT_LANGUAGE)[key]
    return message.format_map(values) if values else message


def ui_count(key: str, count: int, /, **values: object) -> str:
    """Format a complete message with a count and any accompanying values."""
    form = "one" if _language == "en" and count == 1 else "other"
    return ui_text(f"{key}.{form}", count=count, **values)


def ui_choices[T](choices: Iterable[tuple[str, T]]) -> list[tuple[str, T]]:
    """Translate option labels while passing their values through."""
    return [(ui_text(key), value) for key, value in choices]
