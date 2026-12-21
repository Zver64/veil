"""WebSocket relay for the Responses API.

Codex signed in with ChatGPT first opens a WebSocket to `<base>/responses`. Each client
message is a JSON `response.create` (the Responses request body, often with
`previous_response_id` and only the new input items); each server message is one Responses
stream event. The relay redacts every client message before it goes upstream and rehydrates
every server event before it reaches the client. It fails closed: a message veil cannot
redact closes both connections, and nothing of it is forwarded.
"""

from __future__ import annotations

import json
import threading
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.extensions.permessage_deflate import ServerPerMessageDeflateFactory
from websockets.server import ServerProtocol
from websockets.sync.client import connect
from websockets.sync.connection import Connection

# handshake and hop-by-hop headers: each side of the relay makes its own
NOT_FORWARDED = {"host", "connection", "upgrade", "content-length", "accept-encoding", "user-agent",
                 "sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions",
                 "sec-websocket-accept", "sec-websocket-protocol"}


def ws_url(base: str, path: str) -> str:
    u = urlsplit(base.rstrip("/") + path)
    return urlunsplit(({"https": "wss", "http": "ws"}.get(u.scheme, u.scheme),) + tuple(u[1:]))


class Policy:
    """What the relay does with each message; the proxy supplies the redaction pipeline."""

    def __init__(self, redact: Callable[[dict], dict], rewriter: Callable[[], object],
                 on_response: Callable[[dict, object], None] | None = None):
        self.redact, self.rewriter, self.on_response = redact, rewriter, on_response


class Passthrough:
    """Rewriter while protection is off: events reach the client unchanged."""

    def __init__(self):
        self.view: dict = {}

    def feed(self, event: dict) -> list[dict]:
        return [event]


def relay(handler, target: str, policy: Policy, log) -> None:
    """Serve one WebSocket on the socket of `handler` (a BaseHTTPRequestHandler whose request
    line and headers are already parsed) and relay it to `target`."""
    handler.close_connection = True
    sock = handler.connection
    request_bytes = ("\r\n".join([f"GET {handler.path} HTTP/1.1"] +
                                 [f"{k}: {v}" for k, v in handler.headers.items()]) + "\r\n\r\n").encode()
    proto = ServerProtocol(extensions=[ServerPerMessageDeflateFactory()], max_size=None)
    proto.receive_data(request_bytes)
    request = proto.events_received()[0]

    def send_handshake(response) -> None:
        proto.send_response(response)
        for data in proto.data_to_send():
            sock.sendall(data)

    headers = [(k, v) for k, v in handler.headers.items() if k.lower() not in NOT_FORWARDED]
    try:
        upstream = connect(target, additional_headers=headers, user_agent_header=handler.headers.get("user-agent"),
                           max_size=None, open_timeout=20, legacy=True)
    except InvalidStatus as e:  # e.g. 401: the client sees the upstream status and falls back or re-authenticates
        print(f"[veil] websocket upstream refused: {e.response.status_code}", file=log)
        return send_handshake(proto.reject(e.response.status_code, "veil: upstream refused the WebSocket\n"))
    except Exception as e:
        print(f"[veil] websocket upstream failed: {type(e).__name__}", file=log)
        return send_handshake(proto.reject(502, "veil: upstream WebSocket failed\n"))

    response = proto.accept(request)
    send_handshake(response)
    if response.status_code != 101:
        upstream.close()
        return
    client = Connection(sock, proto)
    state = {"rewriter": policy.rewriter(), "exchange": None}

    def close_both(code: int, reason: str) -> None:
        for conn in (client, upstream):
            try:
                conn.close(code, reason)
            except Exception:
                pass

    def downstream() -> None:  # server events -> rehydrated -> client
        try:
            for msg in upstream:
                if isinstance(msg, bytes):
                    client.send(msg)
                    continue
                try:
                    event = json.loads(msg)
                except json.JSONDecodeError:
                    client.send(msg)
                    continue
                rw = state["rewriter"]
                for out in rw.feed(event):
                    client.send(json.dumps(out, ensure_ascii=False))
                if event.get("type") in ("response.completed", "response.done", "response.incomplete",
                                         "response.failed") and policy.on_response and state["exchange"]:
                    policy.on_response(state["exchange"], rw)
                    state["exchange"] = None
        except ConnectionClosed:
            pass
        except Exception as e:
            print(f"[veil] websocket rehydration error {type(e).__name__}", file=log)
        finally:
            close_both(1000, "")

    reader = threading.Thread(target=downstream, daemon=True)
    reader.start()
    try:
        for msg in client:
            if isinstance(msg, bytes):  # unknown binary payload: cannot be redacted
                close_both(1003, "veil: binary messages are not supported")
                break
            try:
                body = json.loads(msg)
                if body.get("type") == "response.create":
                    state["rewriter"] = policy.rewriter()
                exchange = policy.redact(body)
            except Exception as e:  # fail closed: nothing of this message goes upstream
                print(f"[veil] websocket redaction error {type(e).__name__}", file=log)
                close_both(1011, f"veil could not redact message: {type(e).__name__}")
                break
            if body.get("type") == "response.create":
                state["exchange"] = exchange
            upstream.send(json.dumps(exchange["sent"], ensure_ascii=False))
    except ConnectionClosed:
        pass
    finally:
        close_both(1000, "")
        reader.join(timeout=5)
