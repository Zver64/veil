"""Tray icon (Windows): shows the mode (redacting or direct); the window opens from it."""

from __future__ import annotations

import pystray

from .icon import image

TITLES = {"on": "Veil: обезличивание", "direct": "Veil: напрямую, без обезличивания",
          "loading": "Veil: запуск…", "error": "Veil: ошибка"}


class Tray:
    def __init__(self, window):
        self.window, self.status = window, None
        menu = pystray.Menu(
            pystray.MenuItem("Открыть", lambda icon, item: window.show(), default=True),
            pystray.MenuItem("Выход", lambda icon, item: window.quit()),
        )
        self.icon = pystray.Icon("veil", image("loading"), TITLES["loading"], menu)
        self.icon.run_detached()

    def update(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.icon.icon = image(status)
            self.icon.title = TITLES.get(status, "Veil")

    def stop(self) -> None:
        self.icon.stop()
