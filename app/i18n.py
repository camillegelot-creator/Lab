import re

from flask import g, has_request_context
from jinja2.ext import Extension
from markupsafe import Markup

from .schemas import ATTRIBUTE_FIELDS
from .translations_en import EN_PATTERNS, EN_TRANSLATIONS

DEFAULT_LOCALE = "fr"
SUPPORTED_LOCALES = {"fr", "en"}
LOCALE_COOKIE = "lab_locale"
TEXT_NODE = re.compile(r">([^<>]+)<")
LEADING_TEXT = re.compile(r"\A([^<>]+)(?=<|$)")
TRAILING_TEXT = re.compile(r">([^<>]+)$")
TRANSLATABLE_ATTRIBUTE = re.compile(
    r"(\s(?:placeholder|title|aria-label|alt|onsubmit)=)([\"'])(.*?)\2"
)


def get_locale():
    if has_request_context():
        return getattr(g, "locale", DEFAULT_LOCALE)
    return DEFAULT_LOCALE


def translate_text(value):
    if value is None:
        return ""
    text = str(value)
    if get_locale() != "en":
        return text
    stripped = text.strip()
    if not stripped:
        return text
    translated = EN_TRANSLATIONS.get(stripped)
    if translated is None:
        start = 0
        end = len(stripped)
        while start < end and not stripped[start].isalnum():
            start += 1
        while end > start and not stripped[end - 1].isalnum():
            end -= 1
        core = stripped[start:end]
        if core in EN_TRANSLATIONS:
            translated = f"{stripped[:start]}{EN_TRANSLATIONS[core]}{stripped[end:]}"
    if translated is None:
        translated = stripped
        for pattern, replacement in EN_PATTERNS:
            translated = re.sub(pattern, replacement, translated)
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    return f"{leading}{translated}{trailing}"


def translate_static(value):
    text = str(value)
    if get_locale() != "en":
        return Markup(text)
    if "<" not in text:
        return Markup(translate_text(text))
    translated = re.sub(
        r"(<html\s+lang=)[\"']fr[\"']",
        r'\1"en"',
        text,
    )
    translated = LEADING_TEXT.sub(
        lambda match: translate_text(match.group(1)),
        translated,
        count=1,
    )
    translated = TRAILING_TEXT.sub(
        lambda match: f">{translate_text(match.group(1))}",
        translated,
        count=1,
    )
    translated = TEXT_NODE.sub(
        lambda match: f">{translate_text(match.group(1))}<",
        translated,
    )
    translated = TRANSLATABLE_ATTRIBUTE.sub(
        lambda match: (
            f"{match.group(1)}{match.group(2)}{translate_text(match.group(3))}{match.group(2)}"
        ),
        translated,
    )
    return Markup(translated)


def localized_attribute_fields():
    return {
        entry_type: [{**field, "label": translate_text(field["label"])} for field in fields]
        for entry_type, fields in ATTRIBUTE_FIELDS.items()
    }


def template_segments(source):
    position = 0
    markers = ("{{", "{%", "{#")
    closers = {"{{": "}}", "{%": "%}", "{#": "#}"}
    while position < len(source):
        candidates = [
            (source.find(marker, position), marker)
            for marker in markers
            if source.find(marker, position) >= 0
        ]
        if not candidates:
            yield True, source[position:]
            return
        start, marker = min(candidates)
        if start > position:
            yield True, source[position:start]
        end = source.find(closers[marker], start + 2)
        if end < 0:
            yield False, source[start:]
            return
        end += 2
        yield False, source[start:end]
        position = end


class I18nExtension(Extension):
    def preprocess(self, source, name, filename=None):
        return "".join(
            f"{{{{ __static({segment!r}) }}}}" if literal else segment
            for literal, segment in template_segments(source)
        )
