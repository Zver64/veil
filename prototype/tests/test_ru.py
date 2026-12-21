"""Russian support: rules with checksums, name morphology, case forms of seeded names,
the `ru` free-text detector, Russian column names and detector selection."""

import json
import re

import pytest

pytest.importorskip("pymorphy3")
pytest.importorskip("natasha")

from veil import detectors
from veil.anthropic import Policy, redact_request
from veil.detect import KnownValues
from veil.engine import Veil
from veil.ru import morph, names, rules
from veil.ru.detector import RuDetector
from veil.sources.core import classify_name, snake
from veil.vault import Vault


def kinds(text):
    return {(text[s:e], k) for s, e, k in rules.find(text)}


@pytest.fixture(scope="module")
def detector():
    return RuDetector()


@pytest.fixture
def veil(detector):
    v = Veil(Vault(":memory:", b"test-secret"), KnownValues())
    v.ner = detector
    return v


# ── rules ─────────────────────────────────────────────────────────────

def test_identifiers_need_a_valid_checksum():
    found = kinds("ИНН 7707083893, ИНН 7707083894, СНИЛС 112-233-445 95, СНИЛС 112-233-445 96, "
                  "ОГРН 1027700132195, карта 4111 1111 1111 1111, карта 4111 1111 1111 1112")
    assert ("7707083893", "inn10") in found and not any(v == "7707083894" for v, _ in found)
    assert ("112-233-445 95", "snils") in found and not any(v == "112-233-445 96" for v, _ in found)
    assert ("1027700132195", "ogrn13") in found
    assert ("4111 1111 1111 1111", "card") in found and not any(v == "4111 1111 1111 1112" for v, _ in found)


def test_contacts_documents_and_dates():
    found = kinds("тел. +7 (999) 911-46-90, 8 905 557 53 18, паспорт 45 12 345678, родился 03.11.1987, "
                  "договор от 12.03.2026, IP 10.12.4.17 и 127.0.0.1")
    assert ("+7 (999) 911-46-90", "phone_ru") in found and ("8 905 557 53 18", "phone_ru") in found
    assert ("45 12 345678", "passport_ru") in found
    assert ("03.11.1987", "dob") in found
    assert not any(v == "12.03.2026" for v, _ in found)  # a document date is not a birth date
    assert ("10.12.4.17", "ipv4") in found and not any(v == "127.0.0.1" for v, _ in found)


def test_addresses():
    for addr in ("125009, г. Москва, ул. Тверская, д. 7, кв. 12", "г. Казань, пр-кт Победы, д. 17, стр. 2, оф. 287",
                 "Санкт-Петербург, Советская ул., 117к3, кв.55"):
        found = kinds(f"Адрес: {addr}.")
        assert any(k == "address" and v.startswith(addr[:10]) for v, k in found), (addr, found)
    assert not any(k == "address" for _, k in kinds("Офис переехал на улицу Тверскую."))  # no house number


def test_secrets_but_not_placeholders():
    found = kinds('password = "Xk29fjQwe8LmZq"\nAPI_KEY=changeme\nDATABASE_URL=postgres://app:s3cr3t@db.corp.internal/app')
    assert ("Xk29fjQwe8LmZq", "secret") in found
    assert not any(v == "changeme" for v, _ in found)
    assert any(k == "secret" and "s3cr3t" in v for v, k in found)


# ── morphology and names ─────────────────────────────────────────────

def test_case_forms_and_one_key_per_person():
    forms = morph.case_forms("Иванов Пётр Сергеевич")
    assert "Иванову Петру Сергеевичу" in forms and "Ивановым Петром Сергеевичем" in forms
    assert "Кузнец Вере Олеговне" in morph.case_forms("Кузнец Вера Олеговна")  # a woman's noun surname stays
    assert "Зайцу Григорию" in morph.case_forms("Заяц Григорий")              # a man's declines
    assert morph.person_key("Смирновой Анне") == morph.person_key("Смирнова Анна")
    assert morph.is_common_word("Вера") and morph.is_common_word("Мороз") and not morph.is_common_word("Анна")


def test_name_runs_keep_ordinary_words():
    text = "Передал Иванову Петру Сергеевичу. Мороз крепчал, вера в успех. Подписал Заяц Г.П., в логе иванов пётр."
    found = {text[s:e] for s, e, _ in names.morph_names(text)}
    assert {"Иванову Петру Сергеевичу", "Заяц Г.П.", "иванов пётр"} <= found
    assert not found & {"Мороз", "вера"}


def test_name_fields_and_logins():
    text = 'name: billing-api\nfull_name: "Иванов Пётр"\nlogin: ivanov_pv\nauthor = "Marina Sokolova"\nimport requests'
    found = {text[s:e]: k for s, e, k in names.key_values(text) + names.latin_names(text)}
    assert found.get("Иванов Пётр") == "name" and found.get("ivanov_pv") == "username"
    assert found.get("Marina Sokolova") == "name"
    assert "billing-api" not in found and "requests" not in found


# ── seeded names: every case form, one code, exact round trip ────────

def test_seeded_name_matches_its_case_forms():
    known = KnownValues()
    known.add("Иванов Пётр Сергеевич", "name")
    known.add("Вера", "first_name")  # alone a common word: not seeded
    v = Veil(Vault(":memory:", b"test-secret"), known)
    text = "Передал Иванову Петру Сергеевичу. Иванов Пётр Сергеевич ответил. Ивановский проезд. Вера в успех."
    out = v.redact(text)
    assert "Иванов" not in out.replace("Ивановский", "") and "Петру" not in out
    assert "Ивановский проезд" in out and "Вера в успех" in out
    codes = {t.split()[0].split("_")[1] for t in v.vault.tokens() if t.startswith("First_")}
    assert len(codes) == 1  # one person, one code (First_Ab12, First_Ab12_2 ...)
    assert v.rehydrate(out) == text


# ── the ru detector inside veil ───────────────────────────────────────

def test_free_text_round_trip(veil):
    text = ("Клиент Иванову Петру звонил с +7 (999) 911-46-90, ИНН 7707083893, "
            "адрес: 125009, г. Москва, ул. Тверская, д. 7, кв. 12. ООО «Ромашка-Трейд».")
    out = veil.redact(text, free_text=True)
    for real in ("Иванову", "911-46-90", "7707083893", "Тверская", "Ромашка"):
        assert real not in out
    assert veil.rehydrate(out) == text


def test_request_to_the_model_has_no_russian_pii(veil):
    body = {"model": "m", "max_tokens": 10, "messages": [
        {"role": "user", "content": "Почему падает импорт клиента Смирновой Анны, СНИЛС 112-233-445 95?"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.csv"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                      "content": "ФИО;Телефон\nСмирнова Анна;8 905 557 53 18\n"}]}]}
    sent = json.dumps(redact_request(veil, body, Policy()), ensure_ascii=False)
    for real in ("Смирнов", "Анн", "112-233-445 95", "557 53 18"):
        assert real not in sent


# ── seeding sources with Russian column names ─────────────────────────

@pytest.mark.parametrize("column,kind", [
    ("ФИО", "name"), ("Фамилия", "last_name"), ("Имя", "first_name"), ("Телефон", "phone"), ("ИНН", "id_number"),
    ("СНИЛС", "id_number"), ("Паспорт", "id_number"), ("Адрес", "address"), ("Адрес эл. почты", "email"),
    ("IP адрес", "ipv4"), ("Логин", "username"), ("Расчетный счет", "id_number"), ("Сумма", None)])
def test_russian_columns(column, kind):
    assert classify_name("сотрудники", snake(column)) == kind


# ── choosing the detector ─────────────────────────────────────────────

def test_detector_choice(monkeypatch):
    monkeypatch.delenv("VEIL_DETECTOR", raising=False)
    assert detectors.configured(None, False, {}) is None
    assert detectors.configured(None, False, {"detector": "ru"}) == "ru"
    monkeypatch.setenv("VEIL_DETECTOR", "ru")
    assert detectors.configured(None, True, {}) == "gliner"
    assert detectors.configured("tests.test_ru:Nothing", False, {}) == "tests.test_ru:Nothing"
    assert isinstance(detectors.load("ru"), RuDetector)
    with pytest.raises(SystemExit):
        detectors.load("no-such-detector")


# ── pseudonyms keep the shape of Russian identifiers ──────────────────

def test_pseudonyms_keep_shape_and_checksum():
    known = KnownValues()
    for value, kind in (("8 905 557 53 18", "phone"), ("7707083893", "id_number"), ("500100732259", "id_number"),
                        ("112-233-445 95", "id_number"), ("1027700132195", "id_number")):
        known.add(value, kind)
    v = Veil(Vault(":memory:", b"test-secret"), known)
    text = "тел 8 905 557 53 18, ИНН 7707083893 и 500100732259, СНИЛС 112-233-445 95, ОГРН 1027700132195"
    out = v.redact(text)
    fakes = {real: fake for fake, real in v.vault.tokens().items()}
    assert re.fullmatch(r"\+7 \(9\d\d\) 555-\d\d-\d\d", fakes["8 905 557 53 18"])
    assert rules.inn_ok(fakes["7707083893"]) and fakes["7707083893"].startswith("00")
    assert rules.inn_ok(fakes["500100732259"]) and len(fakes["500100732259"]) == 12
    assert rules.snils_ok(fakes["112-233-445 95"]) and rules.ogrn_ok(fakes["1027700132195"])
    assert v.rehydrate(out) == text


def test_value_computed_from_a_phone_pseudonym_comes_back_real():
    known = KnownValues()
    known.add("8 905 557 53 18", "phone")
    v = Veil(Vault(":memory:", b"test-secret"), known)
    fake = v.redact("8 905 557 53 18")
    digits = "".join(c for c in fake if c.isdigit())
    # the model normalises the pseudonym the way the code would; the file gets the real result
    assert v.rehydrate(f'assert normalize("{fake}") == "+{digits}"') == \
        'assert normalize("8 905 557 53 18") == "+79055575318"'


# ── ChatGPT subscription traffic (Codex) ──────────────────────────────

@pytest.mark.parametrize("encoding", ["zstd", "gzip", "deflate"])
def test_compressed_request_body_is_decoded(encoding):
    import gzip, zlib, zstandard
    from veil.proxy import decode_body
    plain = json.dumps({"input": "Смирнова Анна"}, ensure_ascii=False).encode()
    packed = {"zstd": lambda b: zstandard.ZstdCompressor().compress(b), "gzip": gzip.compress,
              "deflate": zlib.compress}[encoding](plain)
    assert decode_body(packed, encoding) == (plain, True)
    assert decode_body(plain, None) == (plain, False)
