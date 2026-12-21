"""What the window controls: the proxy, the client data and the journal. No tkinter here.

The proxy runs in this process. Protection off means the proxy is stopped: the harness then
cannot reach the model at all, so nothing ever goes out unredacted.
"""

from __future__ import annotations

import collections
import json
import os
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


@dataclass
class Entry:
    """One request in the journal. `sent` is what left the computer: pseudonyms only."""
    at: str
    transport: str
    path: str
    status: str
    replaced: dict[str, int]
    sent: str
    findings: list = field(default_factory=list)


class Core:
    def __init__(self, on_change=None):
        self.on_change = on_change or (lambda: None)
        self.lock = threading.Lock()
        self.veil = None
        self.server = None
        self.thread = None
        self.status = "loading"  # loading | off | on | error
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
        if self.status == "on":
            raise RuntimeError("выключите защиту, чтобы сменить порт")
        if not 1024 <= port <= 65535:
            raise ValueError("порт должен быть от 1024 до 65535")
        self._save_settings(port=port)
        self.on_change()

    def set_target(self, target: str) -> None:
        was_on = self.status == "on"
        if was_on:
            self.stop()
        self._save_settings(target=target)
        if was_on:
            self.start()
        self.on_change()

    def set_journal(self, on: bool) -> None:
        self.journal_on = on
        self._save_settings(journal=on)
        self.on_change()

    # -- startup ----------------------------------------------------------------------

    def load(self) -> None:
        """Open the vault and load the Russian detector (a few seconds), then switch protection on."""
        try:
            self.veil = state.load()
            self.veil.ner = detectors.load("ru")
            warm(self.veil.known)
            self.status = "off"
            self.on_change()
            if self._settings().get("protection", True):
                self.start()
        except Exception as e:
            self.status, self.error = "error", f"не удалось запустить: {type(e).__name__}: {e}"
            self.on_change()

    # -- protection -------------------------------------------------------------------

    def start(self) -> None:
        import httpx
        with self.lock:
            if self.status == "on" or self.veil is None:
                return
            t = TARGETS[self.target]
            client = httpx.Client(timeout=httpx.Timeout(600, connect=10))
            handler = make_handler(self.veil, Policy(), t["upstream"], client, observer=self._observe,
                                   openai_upstream=t["upstream"])
            try:
                self.server = LocalHTTPServer(("127.0.0.1", self.port), handler)
            except OSError as e:
                self.status, self.error = "error", f"порт {self.port} занят другой программой ({e.strerror})"
                self.on_change()
                return
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            self.status, self.error = "on", ""
        self._save_settings(protection=True)
        self.on_change()

    def stop(self) -> None:
        with self.lock:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
                self.server = None
            if self.status == "on":
                self.status = "off"
        self._save_settings(protection=False)
        self.on_change()

    def stop_for_exit(self) -> None:
        """Quit: stop the proxy but keep the saved switch, so protection comes back on next start."""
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
        if not self.journal_on or exch.get("sent") is None and exch.get("status") is None:
            return
        sent = json.dumps(exch.get("sent"), ensure_ascii=False, indent=2) if exch.get("sent") is not None else ""
        status = exch.get("status")
        status = "отправлен" if status in (101, 200) else ("заблокирован" if status == "blocked by veil" else str(status))
        self.journal.appendleft(Entry(
            at=time.strftime("%H:%M:%S"), transport="WebSocket" if exch.get("transport") == "websocket" else "HTTPS",
            path=exch.get("path", ""), status=status, replaced=self._replaced(sent),
            sent=sent, findings=exch.get("findings") or []))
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
