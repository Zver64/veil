"""Responses API over WebSocket (Codex signed in with ChatGPT): veil redacts each client
message and rehydrates each server event, and fails closed on what it cannot read."""

import json
import os
import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect
from websockets.sync.server import serve

from veil.anthropic import Policy
from veil.detect import KnownValues
from veil.engine import Veil
from veil.proxy import make_handler
from veil.vault import Vault

NAME, PHONE = "Смирнова Анна Викторовна", "8 905 557 53 18"


@pytest.fixture
def relay(tmp_path, monkeypatch):
    monkeypatch.setenv("VEIL_HOME", str(tmp_path))
    known = KnownValues()
    known.add(NAME, "name")
    known.add(PHONE, "phone")
    veil = Veil(Vault(":memory:", b"test-secret"), known)
    seen: list[dict] = []

    def upstream(ws):  # echoes what the model received, split across two deltas
        for msg in ws:
            body = json.loads(msg)
            seen.append(body)
            text = " ".join(str(i.get("content", [{}])[0].get("text", "")) for i in body.get("input", [])
                            if isinstance(i, dict) and i.get("role") == "user")
            half = len(text) // 2
            for ev in ({"type": "response.created", "response": {"id": "r1"}},
                       {"type": "response.output_text.delta", "item_id": "m1", "content_index": 0, "delta": text[:half]},
                       {"type": "response.output_text.delta", "item_id": "m1", "content_index": 0, "delta": text[half:]},
                       {"type": "response.output_text.done", "item_id": "m1", "content_index": 0, "text": text},
                       {"type": "response.completed", "response": {"id": "r1", "output": []}}):
                ws.send(json.dumps(ev, ensure_ascii=False))

    up = serve(upstream, "127.0.0.1", 0)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{up.socket.getsockname()[1]}"
    px = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(
        veil, Policy(), base, httpx.Client(trust_env=False), log=open(os.devnull, "w"), openai_upstream=base))
    threading.Thread(target=px.serve_forever, daemon=True).start()
    yield f"ws://127.0.0.1:{px.server_port}/backend-api/codex/responses", seen
    px.shutdown()
    up.shutdown()


def _create(text: str, **extra) -> str:
    return json.dumps({"type": "response.create", "model": "gpt-test", "stream": True, **extra,
                       "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}]},
                      ensure_ascii=False)


def _answer(ws) -> str:
    text = ""
    while True:
        ev = json.loads(ws.recv(timeout=10))
        if ev["type"] == "response.output_text.delta":
            text += ev["delta"]
        if ev["type"] == "response.completed":
            return text


def test_messages_are_redacted_and_events_rehydrated(relay):
    url, seen = relay
    question = f"Клиент {NAME}, телефон {PHONE}"
    with connect(url, additional_headers={"authorization": "Bearer x"}) as ws:
        ws.send(_create(question))
        assert _answer(ws) == question
        ws.send(_create(f"Ещё раз {NAME}", previous_response_id="r1"))  # later turn, same connection
        assert _answer(ws) == f"Ещё раз {NAME}"
    upstream_saw = json.dumps(seen, ensure_ascii=False)
    assert NAME not in upstream_saw and "557 53 18" not in upstream_saw and "Смирнов" not in upstream_saw
    assert seen[1]["previous_response_id"] == "r1" and seen[1]["type"] == "response.create"


def test_unreadable_message_closes_the_connection(relay):
    url, seen = relay
    with connect(url) as ws:
        ws.send(f"{NAME} not json")
        with pytest.raises(ConnectionClosed):
            ws.recv(timeout=10)
    assert seen == []


def test_direct_mode_passes_messages_unchanged(tmp_path, monkeypatch):
    """With redaction switched off (the app's direct mode) the WebSocket still works, unchanged."""
    monkeypatch.setenv("VEIL_HOME", str(tmp_path))
    known = KnownValues()
    known.add(NAME, "name")
    veil = Veil(Vault(":memory:", b"test-secret"), known)
    seen = []

    def upstream(ws):
        for msg in ws:
            seen.append(msg)
            ws.send(json.dumps({"type": "response.completed", "response": {"id": "r1", "output": []}}))

    up = serve(upstream, "127.0.0.1", 0)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{up.socket.getsockname()[1]}"
    px = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(
        veil, Policy(), base, httpx.Client(trust_env=False), log=open(os.devnull, "w"), openai_upstream=base,
        redacting=lambda: False))
    threading.Thread(target=px.serve_forever, daemon=True).start()
    try:
        with connect(f"ws://127.0.0.1:{px.server_port}/backend-api/codex/responses") as ws:
            ws.send(_create(f"Клиент {NAME}"))
            assert json.loads(ws.recv(timeout=10))["type"] == "response.completed"
        assert NAME in seen[0]
    finally:
        px.shutdown()
        up.shutdown()
