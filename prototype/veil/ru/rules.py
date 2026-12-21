"""Pattern rules for Russian documents and code: identifiers with checksums, contacts,
addresses, birth dates, internal hosts and secrets. Stdlib only.

find(text) -> list[(start, end, kind)]
"""

from __future__ import annotations

import ipaddress
import re

# ── checksums ─────────────────────────────────────────────────────────


def _digits(s: str) -> list[int]:
    return [int(c) for c in s if c.isdigit()]


def inn_ok(s: str) -> bool:
    d = _digits(s)
    if len(d) == 10:
        w = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        return sum(a * b for a, b in zip(w, d)) % 11 % 10 == d[9]
    if len(d) == 12:
        w1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        w2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        return (sum(a * b for a, b in zip(w1, d)) % 11 % 10 == d[10]
                and sum(a * b for a, b in zip(w2, d)) % 11 % 10 == d[11])
    return False


def snils_ok(s: str) -> bool:
    d = _digits(s)
    if len(d) != 11:
        return False
    total = sum(d[i] * (9 - i) for i in range(9))
    while total > 101:
        total %= 101
    check = 0 if total in (100, 101) else total
    return check == d[9] * 10 + d[10]


def ogrn_ok(s: str) -> bool:
    d = "".join(c for c in s if c.isdigit())
    if len(d) == 13:
        return int(d[:12]) % 11 % 10 == int(d[12])
    if len(d) == 15:
        return int(d[:14]) % 13 % 10 == int(d[14])
    return False


def luhn_ok(s: str) -> bool:
    d = _digits(s)
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, x in enumerate(reversed(d)):
        if i % 2:
            x = x * 2 - 9 if x > 4 else x * 2
        total += x
    return total % 10 == 0


def ip_ok(s: str) -> bool:
    """Any address of a machine: private ones name the company's hosts. Not loopback,
    0.0.0.0, broadcast or documentation ranges, which identify nothing."""
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_reserved
                or str(ip).startswith(("192.0.2.", "198.51.100.", "203.0.113.")) or str(ip).endswith(".255"))


# ── patterns ──────────────────────────────────────────────────────────

NB = r"(?<![\w.\-])"   # not inside a longer word, number or dotted/dashed token
NA = r"(?![\w\-])"
SEP = r"[ \-]?"

NUMBER_RULES: list[tuple[str, re.Pattern, object]] = [
    ("card", re.compile(NB + r"\d{4}(?:[ \-]?\d{4}){2}[ \-]?\d{1,7}" + NA), luhn_ok),
    ("snils", re.compile(NB + r"\d{3}[ \-]?\d{3}[ \-]?\d{3}[ \-]?\d{2}" + NA), snils_ok),
    ("ogrn", re.compile(NB + r"\d{13}(?:\d{2})?" + NA), ogrn_ok),
    ("inn", re.compile(NB + r"\d{10}(?:\d{2})?" + NA), inn_ok),
    # settlement / correspondent account: 20 digits starting 40-47 / 30, optionally grouped
    ("bank_account", re.compile(NB + r"(?:4[0-7]|30)\d{3}[ .]?\d{3}[ .]?\d[ .]?\d{4}[ .]?\d{7}" + NA), None),
    ("bik", re.compile(NB + r"04\d{7}" + NA), None),
]

PHONE = re.compile(
    r"(?<![\w+])(?:\+7|8)" + SEP + r"\(?\d{3}\)?" + SEP + r"\d{3}" + SEP + r"\d{2}" + SEP + r"\d{2}" + NA
    + r"|(?<![\w+)])\(9\d{2}\)" + SEP + r"\d{3}" + SEP + r"\d{2}" + SEP + r"\d{2}" + NA
    + r"|(?<![\w+])\+\d{1,3}" + SEP + r"\(?\d{2,4}\)?(?:[ \-]?\d){6,10}" + NA)
EMAIL = re.compile(r"(?<![\w.+\-])[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
IP = re.compile(NB + r"(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w\-]|\.\d)")
INTERNAL_TLD = r"(?:internal|corp|local|lan|intra|intranet|private|home\.arpa)"
INTERNAL_URL = re.compile(r"\bhttps?://[\w.\-]+\." + INTERNAL_TLD + r"\b[^\s\"'`)<>\]]*")
HOSTNAME = re.compile(r"\b[\w\-]+(?:\.[\w\-]+)*\." + INTERNAL_TLD + r"\b")

PASSPORT_CTX = re.compile(r"паспорт|passport|серия|серии", re.I)
PASSPORT_ANY = re.compile(NB + r"\d{2} ?\d{2}[ №]{0,3}\d{6}" + NA)              # needs a context word
PASSPORT_FMT = re.compile(NB + r"(?:\d{4} ?№ ?\d{6}|\d{2} \d{2} \d{6})" + NA)   # this shape is a passport

YEAR = r"(?:19[2-9]\d|200\d|201[0-2])"   # years in which living adults were born
MONTHS = r"(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*"
BIRTH_CTX = re.compile(r"рожд|birth|dob|д\.\s?р\.|д/р|born", re.I)
OLD_DATE = re.compile(
    r"(?<![\d.\-/])(?:"
    r"(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])[./]" + YEAR +
    r"|" + YEAR + r"-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?![T\d])"
    r"|(?:0?[1-9]|[12]\d|3[01]) " + MONTHS + r" " + YEAR + r"(?:\s?г\.?)?"
    r")(?![\d.\-/])", re.I)
ANY_DATE = re.compile(r"(?<![\d.\-/])(?:\d{1,2}[./]\d{1,2}[./]\d{4}|\d{4}-\d{2}-\d{2})(?![\d.\-/T])")

# Addresses: an optional postal code and settlement, then a street with its house.
_SETTLEMENT = (r"(?:(?:г\.|гор\.|город|пос\.|п\.|пгт\.?|с\.|д\.|дер\.|ст-ца|к\.)\s?)?"
               r"[А-ЯЁ][а-яё]+(?:[\- ][А-ЯЁ][а-яё]+)?")
_STREET_TYPE = (r"(?:ул\.?|улица|пр-кт\.?|пр-т\.?|пр\.|просп\.?|проспект|пер\.?|переулок|ш\.|шоссе|наб\.?|набережная|"
                r"б-р\.?|бул\.?|бульвар|пл\.?|площадь|проезд|пр-д\.?|туп\.?|тупик|мкр\.?|мкрн\.?|микрорайон|аллея|линия)")
_STREET_NAME = r"(?:\d{1,3}-?(?:я|й|ая|ый|ий)\s)?[А-ЯЁ\d][\w\-]*(?:\s[А-ЯЁ][\w\-]*){0,2}"
_HOUSE = (r"(?:,?\s?(?:д\.|дом)\s?\d+[а-яА-Я]?(?:/\d+)?|,?\s\d+[а-яА-Я]?(?:/\d+)?(?:к\d+)?(?:-\d+)?(?=[,\s.;)]|$))")
_UNIT = r"(?:,?\s?(?:корп\.|корпус|к\.|стр\.|строение|лит\.|литера)\s?[\dА-Яа-я]+(?:/\d+)?)"
_FLAT = r"(?:,?\s?(?:кв\.|квартира|оф\.|офис|пом\.|помещение|ком\.|комн\.)\s?\d+[а-я]?)"
_POSTCODE = r"(?:\d{6},?\s?)"
ADDRESS = re.compile(
    r"(?<![\w])" + _POSTCODE + r"?(?:(?:Россия|РФ),\s?)?(?:[А-ЯЁ][а-яё]+\s(?:обл\.|область|край|р-н|район)\.?,?\s?)?"
    r"(?:" + _SETTLEMENT + r",?\s)?"
    + r"(?:" + _STREET_TYPE + r"\s?" + _STREET_NAME + r"|" + _STREET_NAME + r"\s" + _STREET_TYPE + r")"
    + _HOUSE + r"?" + _UNIT + r"*" + _FLAT + r"?"
    + r"(?:,\s?" + _SETTLEMENT + r")?(?:,\s?\d{6})?")
ADDRESS_STRONG = re.compile(r"\d")   # a street without a number is a street name, not an address

# Secrets
SECRET_KV = re.compile(
    r"(?i)(?:pass(?:word|wd|phrase)?|pwd|secret|token|api[_\-]?key|access[_\-]?key|private[_\-]?key|"
    r"client[_\-]?secret|auth(?:orization)?|bearer|пароль|ключ|токен)[\w\-]*[\"']?\s*(?:[:=]|=>)\s*[\"']?"
    r"(?:Bearer\s+|Basic\s+)?([^\s\"'`,;<>]{6,})")
SECRET_TOKEN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{16,}|[a-z]{2,5}_(?:live_|test_)?[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|xox[abprs]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}|y0_[A-Za-z0-9_\-]{20,}"
    r"|eyJ[\w\-]{8,}\.[\w\-]{8,}\.[\w\-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
URL_USERINFO = re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s/@\"'`]+@[^\s\"'`<>]+")
RANDOM_STR = re.compile(r"(?<![\w/.\-])[A-Za-z0-9_\-]{12,}(?![\w/.\-])")
PLACEHOLDER = re.compile(r"^(?:x+|\*+|changeme|password|secret|example|your[_\-].*|<.*>|\$\{.*\}|\{\{.*\}\})$", re.I)


def _random_like(s: str) -> bool:
    """Generated keys mix cases and digits; camelCase identifiers and hex hashes do not."""
    if not (any(c.isupper() for c in s) and any(c.islower() for c in s) and any(c.isdigit() for c in s)):
        return False
    digits = sum(c.isdigit() for c in s)
    switches = sum(1 for a, b in zip(s, s[1:]) if a.isalpha() and b.isalpha() and a.isupper() != b.isupper())
    return digits >= 2 and switches >= 4


def find(text: str) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for kind, rx, check in NUMBER_RULES:
        for m in rx.finditer(text):
            if check is None or check(m.group()):
                out.append((m.start(), m.end(), refine_kind(kind, m.group())))
    for m in PHONE.finditer(text):
        out.append((m.start(), m.end(), refine_kind("phone", m.group())))
    for m in EMAIL.finditer(text):
        out.append((m.start(), m.end(), "email"))
    for m in IP.finditer(text):
        if ip_ok(m.group()):
            out.append((m.start(), m.end(), "ipv4"))
    for m in INTERNAL_URL.finditer(text):
        out.append((m.start(), m.end(), "internal_url"))
    for m in HOSTNAME.finditer(text):
        out.append((m.start(), m.end(), "hostname"))
    for m in PASSPORT_FMT.finditer(text):
        out.append((m.start(), m.end(), "passport_ru"))
    for m in PASSPORT_ANY.finditer(text):
        if PASSPORT_CTX.search(text, max(0, m.start() - 40), m.start()):
            out.append((m.start(), m.end(), "passport_ru"))
    for m in OLD_DATE.finditer(text):
        out.append((m.start(), m.end(), "dob"))
    for m in ANY_DATE.finditer(text):
        if BIRTH_CTX.search(text, max(0, m.start() - 40), m.start()):
            out.append((m.start(), m.end(), "dob"))
    for m in ADDRESS.finditer(text):
        v = m.group().strip(" ,")
        if len(v) > 8 and ADDRESS_STRONG.search(v):
            out.append((m.start(), m.start() + len(m.group().rstrip(" ,")), "address"))
    for m in SECRET_KV.finditer(text):
        if not PLACEHOLDER.match(m.group(1)):
            out.append((m.start(1), m.end(1), "secret"))
    for rx in (SECRET_TOKEN, URL_USERINFO):
        for m in rx.finditer(text):
            out.append((m.start(), m.end(), "secret"))
    for m in RANDOM_STR.finditer(text):
        if _random_like(m.group()):
            out.append((m.start(), m.end(), "secret"))
    return out


# ── kinds with Russian-shaped pseudonyms (see tokens.render_ru) ───────────
PHONE_RU = re.compile(r"^(?:\+7|8)[ \-]?\(?9?\d{2,3}\)?(?:[ \-]?\d){7}$")


def refine_kind(kind: str, value: str) -> str:
    """The kind whose pseudonym keeps the value's shape: a phone stays a Russian phone,
    an INN stays a valid INN of the same length, so code that checks them still works."""
    v = value.strip()
    digits = "".join(c for c in v if c.isdigit())
    if kind in ("phone", "phone_ru") and PHONE_RU.match(v) and len(digits) == 11:
        return "phone_ru"
    if kind in ("inn", "id_number") and len(digits) in (10, 12) and digits == v and inn_ok(v):
        return f"inn{len(digits)}"
    if kind in ("snils", "id_number") and len(digits) == 11 and snils_ok(v):
        return "snils"
    if kind in ("ogrn", "id_number") and digits == v and len(digits) in (13, 15) and ogrn_ok(v):
        return f"ogrn{len(digits)}"
    if kind == "passport" and len(digits) == 10:
        return "passport_ru"
    return kind
