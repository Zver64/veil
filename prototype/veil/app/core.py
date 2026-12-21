"""What the window controls: the proxy, the mode, the client data and the journal. No tkinter here.

The proxy runs in this process for as long as the app runs. The mode decides what it does:
redacting (client data replaced before it leaves) or direct (requests pass through unchanged).
"""

from __future__ import annotations

import collections
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

from .. import detectors, state
from ..anthropic import Policy
from ..detect import KnownValues
from ..proxy import LocalHTTPServer, make_handler
from ..reseed import warm
from ..sources import seed

# Targets of the selector. Only the ChatGPT subscription for now: the harness signs in
# with ChatGPT and its requests go to chatgpt.com/backend-api/codex.
TARGETS = {
    "chatgpt": {"label": "ChatGPT (подписка)", "upstream": "https://chatgpt.com", "path": "/backend-api/codex"},
}
DEFAULT_PORT = 8799
JOURNAL_SIZE = 500

KIND_LABELS = {
    "name": "ФИО", "first_name": "имя", "last_name": "фамилия", "username": "логин",
    "email": "email", "phone": "телефон", "phone_ru": "телефон",
    "inn10": "ИНН", "inn12": "ИНН", "snils": "СНИЛС", "ogrn13": "ОГРН", "ogrn15": "ОГРН",
    "passport_ru": "паспорт", "address": "адрес", "dob": "дата рождения", "card": "карта",
    "bank_account": "счёт", "bik": "БИК", "secret": "секрет", "company": "организация",
    "ipv4": "IP", "hostname": "хост", "internal_url": "внутренний адрес", "id_number": "номер документа",
}


DATA_URL = re.compile(r"^data:([\w.+/-]+)?(?:;[^,]*)?,")
ATTACHMENT_KEYS = {"image_url", "file_data", "data", "input_audio", "b64_json"}


def _size(n: int) -> str:
    return f"{n / 1048576:.1f} МБ" if n >= 1048576 else f"{max(1, n // 1024)} КБ"


def strip_attachments(v):
    """The journal shows attachments (images, files, audio) as a note, never their contents."""
    if isinstance(v, dict):
        return {k: (_note(x) if k in ATTACHMENT_KEYS and isinstance(x, str) and len(x) > 256 else strip_attachments(x))
                for k, x in v.items()}
    if isinstance(v, list):
        return [strip_attachments(x) for x in v]
    if isinstance(v, str) and DATA_URL.match(v):
        return _note(v)
    return v


def _note(s: str) -> str:
    m = DATA_URL.match(s)
    kind = (m.group(1) if m and m.group(1) else "файл")
    payload = s[m.end():] if m else s
    return f"[вложение: {kind}, {_size(len(payload) * 3 // 4)}]"


@dataclass
class Entry:
    """One request in the journal, both ends of it: what the program sent and what left the
    computer, what the model answered and what the program got back. Kept in memory only."""
    at: str
    transport: str
    path: str
    status: str
    replaced: dict[str, int]
    incoming: str = ""
    outgoing: str = ""
    model_reply: str = ""
    returned: str = ""
    findings: list = field(default_factory=list)


class Core:
    def __init__(self, on_change=None):
        self.on_change = on_change or (lambda: None)
        self.lock = threading.Lock()
        self.veil = None
        self.server = None
        self.thread = None
        self.status = "loading"  # loading | on (redacting) | direct (no redaction) | error
        self.redacting = True
        self.error = ""
        self.journal: collections.deque[Entry] = collections.deque(maxlen=JOURNAL_SIZE)
        self.journal_on = bool(self._settings().get("journal", False))
        self.busy = ""

    # -- settings -----------------------------------------------------------------

    def _settings(self) -> dict:
        return state.config().get("app", {})

    def _save_settings(self, **kw) -> None:
        cfg = state.config()
        cfg.setdefault("app", {}).update(kw)
        cfg["detector"] = "ru"
        state.save_config(cfg)

    @property
    def port(self) -> int:
        return int(self._settings().get("port", DEFAULT_PORT))

    @property
    def target(self) -> str:
        t = self._settings().get("target", "chatgpt")
        return t if t in TARGETS else "chatgpt"

    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}{TARGETS[self.target]['path']}"

    def set_port(self, port: int) -> None:
        if not 1024 <= port <= 65535:
            raise ValueError("порт должен быть от 1024 до 65535")
        self._save_settings(port=port)
        self._restart()

    def set_target(self, target: str) -> None:
        self._save_settings(target=target)
        self._restart()

    def set_journal(self, on: bool) -> None:
        self.journal_on = on
        self._save_settings(journal=on)
        self.on_change()

    # -- startup ----------------------------------------------------------------------

    def load(self) -> None:
        """Open the vault, load the Russian detector (a few seconds) and start the proxy."""
        try:
            self.veil = state.load()
            self.veil.ner = detectors.load("ru")
            warm(self.veil.known)
            self.redacting = bool(self._settings().get("redacting", True))
            self._serve()
        except Exception as e:
            self.status, self.error = "error", f"не удалось запустить: {type(e).__name__}: {e}"
            self.on_change()

    # -- proxy and mode ---------------------------------------------------------------

    def set_redacting(self, on: bool) -> None:
        """The mode switch. The proxy keeps running either way: with redaction off, requests and
        replies pass through unchanged, so the harness keeps working."""
        self.redacting = on
        self._save_settings(redacting=on)
        if self.status in ("on", "direct"):
            self.status = "on" if on else "direct"
        self.on_change()

    def _serve(self) -> None:
        import httpx
        with self.lock:
            t = TARGETS[self.target]
            client = httpx.Client(timeout=httpx.Timeout(600, connect=10))
            handler = make_handler(self.veil, Policy(), t["upstream"], client, observer=self._observe,
                                   openai_upstream=t["upstream"], redacting=lambda: self.redacting)
            try:
                self.server = LocalHTTPServer(("127.0.0.1", self.port), handler)
            except OSError as e:
                self.status, self.error = "error", f"порт {self.port} занят другой программой ({e.strerror})"
                self.on_change()
                return
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.status, self.error = ("on" if self.redacting else "direct"), ""
        self.on_change()

    def _restart(self) -> None:
        if self.veil is None:
            return self.on_change()
        self.stop_for_exit()
        self._serve()

    def stop_for_exit(self) -> None:
        with self.lock:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
                self.server = None

    # -- client data ------------------------------------------------------------------

    def sources(self) -> list[str]:
        return state.load_sources(self.veil.vault.cipher) if self.veil else []

    def known_count(self) -> int:
        return len(self.veil.known) if self.veil else 0

    def add_sources(self, paths: list[str]) -> str:
        """Read the files, remember them, and report how many values were found."""
        before = len(self.veil.known)
        for path in paths:
            seed(self.veil.known, path)
        state.save_known(self.veil.known, self.veil.vault.cipher)
        state.remember_sources(paths, self.veil.vault.cipher)
        warm(self.veil.known)
        self.on_change()
        return f"добавлено значений: {len(self.veil.known) - before}"

    def remove_source(self, path: str) -> None:
        """Forget a source: the remaining sources are read again from scratch."""
        rest = [s for s in self.sources() if s != path]
        known = KnownValues()
        for s in rest:
            if os.path.exists(s):
                seed(known, s)
        warm(known)
        self.veil.known = known
        state.save_known(known, self.veil.vault.cipher)
        state.save_sources(rest, self.veil.vault.cipher)
        self.on_change()

    # -- journal ----------------------------------------------------------------------

    def clear_journal(self) -> None:
        self.journal.clear()
        self.on_change()

    def _observe(self, exch: dict) -> None:
        if not self.journal_on:
            return
        dump = lambda v: "" if v is None else (strip_attachments(v) if isinstance(v, str) else
                                               json.dumps(strip_attachments(v), ensure_ascii=False, indent=2))
        transport = "WebSocket" if exch.get("transport") == "websocket" else "HTTPS"
        if exch.get("passthrough"):
            body = dump(exch.get("sent"))
            self.journal.appendleft(Entry(
                at=time.strftime("%H:%M:%S"), transport=transport, path=exch.get("path", ""), status="напрямую",
                replaced={}, incoming=body, outgoing=body,
                model_reply="(в режиме «напрямую» ответ передаётся без разбора)"))
            return self.on_change()
        status = exch.get("status")
        status = "отправлен" if status in (101, 200) else ("заблокирован" if status == "blocked by veil" else str(status))
        sent, view = dump(exch.get("sent")), exch.get("model_view")
        reply = dump(view)
        self.journal.appendleft(Entry(
            at=time.strftime("%H:%M:%S"), transport=transport, path=exch.get("path", ""), status=status,
            replaced=self._replaced(sent), incoming=dump(exch.get("original")), outgoing=sent,
            model_reply=reply, returned=self.veil.rehydrate(reply) if reply else "",
            findings=exch.get("findings") or []))
        self.on_change()

    def _replaced(self, sent: str) -> dict[str, int]:
        """Hidden values in what was sent, by kind of data. One person or one number counts
        once, whatever its case forms or spellings (they share a group in the vault)."""
        vault = self.veil.vault
        seen: set[tuple[str, str]] = set()
        for (kind, _), token in list(getattr(vault, "_by_value", {}).items()):
            if token and token in sent:
                label = KIND_LABELS.get(kind, kind)
                seen.add((label, getattr(vault, "_group_of", {}).get(token) or token))
        kinds: dict[str, int] = {}
        for label, _ in seen:
            kinds[label] = kinds.get(label, 0) + 1
        return kinds
