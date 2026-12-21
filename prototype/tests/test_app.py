"""The Windows app's core (no window): protection on/off, client data from Excel, the journal."""

import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("natasha")

from veil.detect import KnownValues
from veil.sources.files import seed_files

NAME, PHONE, INN = "Смирнова Анна Викторовна", "8 905 557 53 18", "7707083893"


def _xlsx(path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["ФИО", "Телефон", "ИНН"])
    ws.append([NAME, PHONE, int(INN)])  # an INN typed into Excel as a number
    wb.save(path)


def test_excel_sources_are_read(tmp_path):
    path = tmp_path / "клиенты.xlsx"
    _xlsx(path)
    known = KnownValues()
    seed_files(known, [str(path)])
    values = set(known._entries)
    assert NAME in values and INN in values


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv("VEIL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VEIL_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("VEIL_TOKEN_SECRET", base64.b64encode(os.urandom(32)).decode())
    seen = []

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.rfile.read(int(self.headers["content-length"])).decode())
            body = b'{"output": []}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    from veil.app import core as core_mod
    monkeypatch.setitem(core_mod.TARGETS, "chatgpt", {**core_mod.TARGETS["chatgpt"],
                                                       "upstream": f"http://127.0.0.1:{up.server_port}"})
    c = core_mod.Core()
    c.set_port(up.server_port + 1 if up.server_port < 65535 else 20000)
    c.load()
    yield c, seen
    c.stop_for_exit()
    up.shutdown()


def test_protection_journal_and_client_data(core, tmp_path):
    c, seen = core
    assert c.status == "on" and c.redacting and c.address().endswith("/backend-api/codex")
    path = tmp_path / "клиенты.xlsx"
    _xlsx(path)
    c.add_sources([str(path)])
    assert c.sources() == [str(path)] and c.known_count() > 0
    c.set_journal(True)
    body = {"model": "m", "input": [{"type": "message", "role": "user",
                                     "content": [{"type": "input_text", "text": f"{NAME}, тел. {PHONE}, ИНН {INN}"}]}]}
    r = httpx.post(c.address() + "/responses", json=body, trust_env=False)
    assert r.status_code == 200
    assert NAME not in seen[0] and "557 53 18" not in seen[0] and INN not in seen[0]
    entry = c.journal[0]
    assert entry.status == "отправлен" and NAME in entry.incoming and NAME not in entry.outgoing
    assert entry.replaced.get("ФИО") == 1 and entry.replaced.get("телефон") == 1 and entry.replaced.get("ИНН") == 1

    c.set_redacting(False)  # direct mode: the harness keeps working, nothing is replaced
    assert c.status == "direct"
    r = httpx.post(c.address() + "/responses", json=body, trust_env=False)
    assert r.status_code == 200 and NAME in seen[1] and INN in seen[1]
    assert c.journal[0].status == "напрямую" and NAME in c.journal[0].outgoing
    c.set_redacting(True)
    httpx.post(c.address() + "/responses", json=body, trust_env=False)
    assert NAME not in seen[2]

    c.remove_source(str(path))
    assert c.sources() == [] and c.known_count() == 0


def test_journal_keeps_attachments_out():
    from veil.app.core import strip_attachments
    image = "data:image/png;base64," + "A" * 40000
    body = {"input": [{"type": "message", "content": [{"type": "input_text", "text": "смотри"},
                                                       {"type": "input_image", "image_url": image}]}]}
    out = json.dumps(strip_attachments(body), ensure_ascii=False)
    assert "AAAA" not in out and "[вложение: image/png, 29 КБ]" in out and "смотри" in out
