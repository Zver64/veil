"""Russian morphology for names: is a word a name, its case forms, its nominative.

pymorphy3 (MIT) with its bundled dictionary: no model download, ~35 MB of memory.
"""

from __future__ import annotations

import functools
import re

import pymorphy3

NAME_TAGS = ("Name", "Surn", "Patr")
CASES = ("nomn", "gent", "datv", "accs", "ablt", "loct")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")

_morph = pymorphy3.MorphAnalyzer()


def has_cyrillic(s: str) -> bool:
    return bool(CYRILLIC.search(s))


SURNAME_SUFFIX = re.compile(r"(?:ов|ев|ёв|ин|ын|ова|ева|ёва|ина|ына|ский|ская|цкий|цкая|ых|их)$", re.I)


@functools.lru_cache(maxsize=200_000)
def name_kind(word: str) -> int:
    """2: a name, surname or patronymic is a likely reading of the word (score >= 0.4).
    1: it is a possible reading (Вера, Роман, Мороз), or the word has a surname ending.
    0: not a name."""
    parses = _morph.parse(word)
    if any(any(t in p.tag for t in NAME_TAGS) and p.score >= 0.4 for p in parses):
        return 2
    if any(any(t in p.tag for t in NAME_TAGS) for p in parses[:4]):
        return 1
    if len(word) > 4 and SURNAME_SUFFIX.search(word):
        return 1
    return 0


def is_common_word(word: str) -> bool:
    """A single Cyrillic word that is more often an ordinary word than a name (вера, мороз)."""
    return " " not in word and has_cyrillic(word) and name_kind(word) < 2


def _is_name(p) -> bool:
    return any(t in p.tag for t in NAME_TAGS)


def _nominative_parse(word: str, gender: str | None = None):
    """The reading of a word as the nominative of a name part. A seeded value is in the
    nominative, which settles Белова (a woman) against Белова (genitive of Белов)."""
    parses = [p for p in _morph.parse(word) if "nomn" in p.tag and "sing" in p.tag]
    for want in (lambda p: _is_name(p) and (gender is None or p.tag.gender in (gender, None) or "ms-f" in p.tag),
                 _is_name,
                 lambda p: p.tag.POS == "NOUN" and gender != "femn"):  # Кузнец, Заяц: men's decline as nouns
        for p in parses:
            if want(p):
                return p
    return None


def _match_case(src: str, dst: str) -> str:
    if src.isupper() and len(src) > 1:
        return dst.upper()
    if src[:1].isupper():
        return dst[:1].upper() + dst[1:]
    return dst


def _gender(words: list[str]) -> str | None:
    """Gender of the person, from the first word read as a name part in the nominative."""
    for w in words:
        if not has_cyrillic(w) or w.endswith("."):
            continue
        p = _nominative_parse(w)
        if p is not None and _is_name(p) and p.tag.gender in ("masc", "femn"):
            return p.tag.gender
    return None


def _inflect_word(word: str, case: str, gender: str | None) -> str | None:
    if not has_cyrillic(word) or len(word) < 2 or word.endswith("."):
        return word  # initials and Latin parts stay as they are
    p = _nominative_parse(word, gender)
    if p is None:
        # a woman's surname that is an ordinary noun (Кузнец Вера) does not decline
        return word if gender == "femn" and word[:1].isupper() else None
    form = p.inflect({case, "sing"})
    return _match_case(word, form.word) if form is not None else None


@functools.lru_cache(maxsize=50_000)
def case_forms(value: str) -> tuple[str, ...]:
    """The six case forms of a Russian personal name ("Иванов Пётр" -> "Иванову Петру", ...).
    Empty if any part is not recognised as a name."""
    words = value.split()
    if not words or not has_cyrillic(value):
        return ()
    gender = _gender(words)
    out = []
    for case in CASES:
        parts = [_inflect_word(w, case, gender) for w in words]
        if any(p is None for p in parts):
            return ()
        out.append(" ".join(parts))
    forms = set(out)
    forms |= {f.replace("ё", "е").replace("Ё", "Е") for f in forms}  # Пётр is often written Петр
    forms.discard(value)
    return tuple(sorted(forms))


@functools.lru_cache(maxsize=50_000)
def person_key(value: str) -> str:
    """One key for every case form of a name, from the dictionary forms of its words:
    "Иванову Петру" and "Иванов Пётр" -> "иванов пётр". Women's surnames reduce to the
    men's form (Смирновой -> смирнов), which keeps the key the same across cases."""
    parts = []
    for w in value.split():
        if has_cyrillic(w) and not w.endswith("."):
            parses = _morph.parse(w)
            # a declinable reading first: Анне is the dative of Анна before it is Anne
            p = next((p for p in parses if _is_name(p) and "Fixd" not in p.tag), None) or next(
                (p for p in parses if _is_name(p)), None) or next((p for p in parses if p.tag.POS == "NOUN"), None)
            w = p.normal_form if p is not None else w
        parts.append(w.lower().replace("ё", "е"))
    return " ".join(parts)
