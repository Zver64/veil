"""Personal names without a model: runs of words that Russian morphology reads as name
parts, and values of name-like fields in code, configs and dumps."""

from __future__ import annotations

import functools
import re

from .morph import name_kind

WORD = re.compile(r"[А-ЯЁа-яё]+(?:-[А-ЯЁа-яё]+)?")
INITIALS = re.compile(r"[А-ЯЁ]\.\s?(?:[А-ЯЁ]\.)?")
# Surname with two initials, either side: "Заяц Г.П.", "И. И. Иванов". The shape alone is enough.
SURNAME_INITIALS = re.compile(
    r"(?<![\w.])[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s[А-ЯЁ]\.\s?[А-ЯЁ]\.(?!\w)"
    r"|(?<![\w.])[А-ЯЁ]\.\s?[А-ЯЁ]\.\s?[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?(?!\w)")


def morph_names(text: str) -> list[tuple[int, int, str]]:
    """Name runs: "Иванову Петру Сергеевичу", "иванов пётр" in a log line, "Иванов И.И.".
    A single word counts only when capitalised and a name is its most likely reading,
    so "вера в успех" and "Мороз крепчал" stay; "Вера Кузнец" is caught by the run."""
    toks = list(WORD.finditer(text))
    out = []
    i = 0
    while i < len(toks):
        run = []
        j = i
        while j < len(toks):
            t = toks[j]
            if run and not re.fullmatch(r"[ \t]+", text[toks[j - 1].end():t.start()]):
                break
            k = name_kind(t.group())
            if not k:
                break
            run.append((t, k))
            j += 1
        if not run:
            i += 1
            continue
        strong = sum(1 for _, k in run if k == 2)
        caps = all(t.group()[0].isupper() for t, _ in run)
        start, end = run[0][0].start(), run[-1][0].end()
        # surname followed by initials: Иванов И.И. / Иванов И. И.
        m = INITIALS.match(text, end + 1) if end < len(text) and text[end] == " " else None
        if strong and caps and m:
            end = m.end()
        # initials before a surname: И.И. Иванов
        before = re.search(r"(?:[А-ЯЁ]\.\s?){1,2}\s?$", text[max(0, start - 6):start])
        if strong and caps and before:
            start -= len(before.group())
        if (len(run) == 1 and strong and caps) or (len(run) >= 2 and strong):
            out.append((start, end, "name"))
        i = j
    out += [(m.start(), m.end(), "name") for m in SURNAME_INITIALS.finditer(text)]
    return out


# Field names whose value is a person, a login, or maybe a person (name: billing-api is a service).
PERSON_KEYS = (r"full_?name|first_?name|last_?name|middle_?name|sur_?name|given_?name|family_?name|patronymic|"
               r"fio|фио|имя|фамилия|отчество")
LOGIN_KEYS = r"login|username|user_?name|nick(?:name)?|telegram|tg|handle"
MAYBE_KEYS = (r"name|author|assignee|reporter|owner|manager|contact_?person|responsible|signer|"
              r"ответственный|исполнитель|автор|клиент|сотрудник")
KEYS = f"(?P<key>{PERSON_KEYS}|{LOGIN_KEYS}|{MAYBE_KEYS})"
KEY_VALUE = re.compile(
    r"(?im)[\"']?\b(?:\w+_)?" + KEYS + r"\b[\"']?\s*(?:[:=]|=>)\s*[\"'](?P<q>[^\"'\n]{2,60})[\"']")
KEY_VALUE_YAML = re.compile(
    r"(?im)^\s*-?\s*(?:\w+_)?" + KEYS + r"\s*:\s*(?P<q>[^\s\"'#\[{|>&*][^\n#]{1,60}?)\s*$")
NOT_A_NAME = re.compile(r"[@{}$<>/\\]|^\d+$|^(?:true|false|null|none|admin|root|user|test|string|str|int)$", re.I)
LOOKS_LIKE_PERSON = re.compile(r"[А-ЯЁа-яё]|^[A-Z][a-z]+(?:[ .][A-Z][a-z]*\.?)+$")


def key_values(text: str) -> list[tuple[int, int, str]]:
    out = []
    for rx in (KEY_VALUE, KEY_VALUE_YAML):
        for m in rx.finditer(text):
            v, key = m.group("q").strip(), m.group("key").lower()
            if NOT_A_NAME.search(v):
                continue
            if re.fullmatch(LOGIN_KEYS, key):
                kind = "username"
            elif re.fullmatch(PERSON_KEYS, key) or LOOKS_LIKE_PERSON.search(v):
                kind = "name"
            else:
                continue
            out.append((m.start("q"), m.start("q") + len(m.group("q").rstrip()), kind))
    return out


# ── transliterated names and name-based logins ─────────────────────────
_TRANSLIT = [("shch", "щ"), ("sch", "щ"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("tz", "ц"), ("ch", "ч"),
             ("sh", "ш"), ("yu", "ю"), ("iu", "ю"), ("ya", "я"), ("ia", "я"), ("yo", "ё"), ("ye", "е"),
             ("iy", "ий"), ("yy", "ый"), ("ie", "ье"), ("a", "а"), ("b", "б"), ("v", "в"), ("w", "в"),
             ("g", "г"), ("d", "д"), ("e", "е"), ("z", "з"), ("i", "и"), ("j", "й"), ("k", "к"), ("l", "л"),
             ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"),
             ("f", "ф"), ("h", "х"), ("c", "ц"), ("y", "ы"), ("x", "кс"), ("q", "к")]


def translit(word: str) -> str:
    w, out, i = word.lower(), [], 0
    while i < len(w):
        for lat, cyr in _TRANSLIT:
            if w.startswith(lat, i):
                out.append(cyr)
                i += len(lat)
                break
        else:
            out.append(w[i])
            i += 1
    s = "".join(out)
    return re.sub(r"([аеиоуэюя])ы$", r"\1й", s)  # Andrey, Sergey: final y after a vowel


@functools.lru_cache(maxsize=100_000)
def _surname_like(latin: str) -> bool:
    """A transliterated piece that Russian morphology reads as a surname (or a first name)."""
    from .morph import _morph
    cyr = translit(latin)
    return any(any(t in p.tag for t in ("Surn", "Name")) and p.score >= 0.4 for p in _morph.parse(cyr))


LATIN_PAIR = re.compile(r"(?<![\w.@])([A-Z][a-z]{2,})\s([A-Z][a-z]{2,})(?![\w@])")
LOGIN = re.compile(r"(?<![\w.@/\\-])@?[a-z][a-z0-9]*(?:[._\-][a-z0-9]+){0,2}(?![\w@/\\-])")
CODE_CONTEXT = re.compile(r"[(=:]\s*$")


def latin_names(text: str) -> list[tuple[int, int, str]]:
    """"Marina Sokolova" and logins built from a surname: abelousov, sokolova.m, ivanov_pv, @lev_tikhonov."""
    out = []
    for m in LATIN_PAIR.finditer(text):
        a, b = m.group(1), m.group(2)
        if _surname_like(a) and _surname_like(b):
            out.append((m.start(), m.end(), "name"))
    for m in LOGIN.finditer(text):
        tok = m.group().lstrip("@")
        pieces = [p for p in re.split(r"[._\-\d]+", tok) if p]
        hit = False
        for p in pieces:
            if len(p) < 5:
                continue
            # the surname itself, or one or two initials glued in front: abelousov, pkuzmin
            if any(_surname_like(c) and translit(c)[-2:] in ("ов", "ев", "ин", "ын", "ва", "на", "ий", "ая", "ой")
                   for c in (p, p[1:], p[2:]) if len(c) >= 5):
                hit = True
                break
        if hit:
            out.append((m.start(), m.end(), "username"))
    return out
