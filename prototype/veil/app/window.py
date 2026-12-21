"""The window: the mode switch (redacting or direct), the address to paste into the harness, where requests go,
client data, and the journal. Closing the window keeps veil running in the tray (Windows)."""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import TARGETS, Core
from .icon import image

STATUS_TEXT = {
    "loading": ("Запуск… загружается русский детектор", "#8a8a8a"),
    "on": ("Режим: обезличивание", "#1f8a3b"),
    "direct": ("Режим: напрямую, без обезличивания", "#d35400"),
    "error": ("Ошибка", "#c0392b"),
}
FILE_TYPES = [("Данные клиентов", "*.xlsx *.csv *.json *.jsonl"), ("Все файлы", "*.*")]


class Window:
    def __init__(self, core: Core):
        self.core = core
        self.dirty = threading.Event()
        core.on_change = self.dirty.set
        self.tray = None

        self.root = tk.Tk()
        from .version import VERSION
        self.root.title(f"Veil {VERSION} — обезличивание данных")
        self.root.geometry("900x680")
        self.root.minsize(760, 560)
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(image("on"))
            self.root.iconphoto(True, self._icon)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self._build()
        self.root.after(300, self._poll)

    # -- layout -----------------------------------------------------------------------

    def _build(self) -> None:
        pad = {"padx": 12, "pady": 6}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        self.toggle = ttk.Button(top, text="Отправлять напрямую", command=self._toggle, width=26)
        self.toggle.pack(side="left")
        self.status = tk.Label(top, text="", anchor="w", font=("Segoe UI", 11, "bold"))
        self.status.pack(side="left", padx=12, fill="x", expand=True)

        conn = ttk.LabelFrame(self.root, text="Подключение")
        conn.pack(fill="x", **pad)
        ttk.Label(conn, text="Куда пересылать:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        self.target = ttk.Combobox(conn, state="readonly", width=30,
                                   values=[t["label"] for t in TARGETS.values()])
        self.target.grid(row=0, column=1, sticky="w", padx=8, pady=6)
        self.target.bind("<<ComboboxSelected>>", self._target_changed)
        ttk.Label(conn, text="Адрес для программы:").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        self.address = ttk.Entry(conn, width=52)
        self.address.grid(row=1, column=1, sticky="we", padx=8, pady=6)
        ttk.Button(conn, text="Копировать", command=self._copy).grid(row=1, column=2, padx=8, pady=6)
        ttk.Label(conn, text="Порт:").grid(row=2, column=0, sticky="w", padx=8, pady=6)
        portrow = ttk.Frame(conn)
        portrow.grid(row=2, column=1, sticky="w", padx=8, pady=6)
        self.port = ttk.Entry(portrow, width=8)
        self.port.pack(side="left")
        ttk.Button(portrow, text="Сменить", command=self._port_changed).pack(side="left", padx=6)
        self._wrapping(ttk.Label(conn, foreground="#666", justify="left",
                                 text="Вставьте адрес в настройки программы, через которую работаете с ChatGPT "
                                      "(например, openai_base_url в Codex). Программа работает через Veil в обоих режимах: "
                                      "в режиме «напрямую» запросы просто не обезличиваются.")).grid(row=3, column=0, columnspan=3, sticky="we", padx=8, pady=(0, 8))
        conn.columnconfigure(1, weight=1)

        data = ttk.LabelFrame(self.root, text="Данные клиентов")
        data.pack(fill="x", **pad)
        self.sources = tk.Listbox(data, height=4)
        self.sources.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        side = ttk.Frame(data)
        side.pack(side="left", fill="y", padx=8, pady=8)
        ttk.Button(side, text="Добавить файлы…", command=self._add_files).pack(fill="x", pady=2)
        ttk.Button(side, text="Добавить папку…", command=self._add_folder).pack(fill="x", pady=2)
        ttk.Button(side, text="Убрать", command=self._remove_source).pack(fill="x", pady=2)
        self.known = ttk.Label(side, text="", foreground="#666")
        self.known.pack(fill="x", pady=(8, 0))

        log = ttk.LabelFrame(self.root, text="Журнал")
        log.pack(fill="both", expand=True, **pad)
        bar = ttk.Frame(log)
        bar.pack(fill="x", padx=8, pady=(6, 0))
        self.journal_on = tk.BooleanVar(value=self.core.journal_on)
        ttk.Checkbutton(bar, text="Вести журнал", variable=self.journal_on,
                        command=lambda: self.core.set_journal(self.journal_on.get())).pack(side="left")
        ttk.Button(bar, text="Очистить", command=self.core.clear_journal).pack(side="left", padx=8)
        self._wrapping(ttk.Label(log, foreground="#666", justify="left",
                                 text="Журнал показывает оба конца: что пришло от программы и что ушло модели, "
                                      "что ответила модель и что вернулось в программу. Он хранится только в памяти: "
                                      "«Очистить» и выход из Veil стирают его. Нажмите на строку, чтобы увидеть запрос.")).pack(fill="x", padx=8, pady=(4, 0))
        split = ttk.PanedWindow(log, orient="vertical")
        split.pack(fill="both", expand=True, padx=8, pady=8)
        cols = ("at", "transport", "status", "replaced")
        self.table = ttk.Treeview(split, columns=cols, show="headings", height=8)
        for c, title, width in (("at", "Время", 80), ("transport", "Канал", 90),
                                ("status", "Статус", 110), ("replaced", "Заменено", 480)):
            self.table.heading(c, text=title)
            self.table.column(c, width=width, anchor="w")
        self.table.bind("<<TreeviewSelect>>", self._show_entry)
        split.add(self.table, weight=1)
        self.detail = tk.Text(split, height=8, wrap="word", font=("Consolas", 10))
        split.add(self.detail, weight=1)

    @staticmethod
    def _wrapping(label: ttk.Label) -> ttk.Label:
        label.bind("<Configure>", lambda e: label.config(wraplength=max(200, e.width - 4)))
        return label

    # -- actions ----------------------------------------------------------------------

    def _toggle(self) -> None:
        self.core.set_redacting(not self.core.redacting)

    def _target_changed(self, _event=None) -> None:
        label = self.target.get()
        key = next(k for k, t in TARGETS.items() if t["label"] == label)
        threading.Thread(target=self.core.set_target, args=(key,), daemon=True).start()

    def _port_changed(self) -> None:
        try:
            port = int(self.port.get())
        except ValueError:
            return messagebox.showerror("Порт", "порт должен быть числом")
        try:
            self.core.set_port(port)
        except ValueError as e:
            messagebox.showerror("Порт", str(e))

    def _copy(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.core.address())

    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(title="Файлы с данными клиентов", filetypes=FILE_TYPES)
        if paths:
            self._seed(list(paths))

    def _add_folder(self) -> None:
        path = filedialog.askdirectory(title="Папка с данными клиентов")
        if path:
            self._seed([path])

    def _seed(self, paths: list[str]) -> None:
        self.core.busy = "Читаю файлы…"
        self.dirty.set()

        def work():
            try:
                self.core.busy = self.core.add_sources(paths)
            except Exception as e:
                self.core.busy = f"не удалось прочитать: {type(e).__name__}: {e}"
            self.dirty.set()
        threading.Thread(target=work, daemon=True).start()

    def _remove_source(self) -> None:
        sel = self.sources.curselection()
        if not sel:
            return
        path = self.core.sources()[sel[0]]
        if messagebox.askyesno("Убрать источник", f"Убрать {path}?\nОстальные источники будут прочитаны заново."):
            threading.Thread(target=self.core.remove_source, args=(path,), daemon=True).start()

    def _show_entry(self, _event=None) -> None:
        sel = self.table.selection()
        if not sel:
            return
        idx = self.table.index(sel[0])
        entries = list(self.core.journal)
        if idx >= len(entries):
            return
        e = entries[idx]
        parts = [f"{e.at}  {e.transport}  {e.path}  {e.status}"]
        if e.findings:
            parts.append(f"Проверка на выходе: {len(e.findings)} замечаний")
        for title, text in (("ПРИШЛО ОТ ПРОГРАММЫ", e.incoming), ("УШЛО МОДЕЛИ", e.outgoing),
                            ("ОТВЕТ МОДЕЛИ", e.model_reply), ("ВЕРНУЛОСЬ В ПРОГРАММУ", e.returned)):
            if text:
                parts.append(f"── {title} ──\n{text}")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", "\n\n".join(parts))

    # -- refresh ----------------------------------------------------------------------

    def _poll(self) -> None:
        if self.dirty.is_set():
            self.dirty.clear()
            self._refresh()
        self.root.after(300, self._poll)

    def _refresh(self) -> None:
        c = self.core
        text, color = STATUS_TEXT[c.status]
        if c.status == "error":
            text = f"Ошибка: {c.error}"
        self.status.config(text=text, fg=color)
        self.toggle.config(text="Отправлять напрямую" if c.redacting else "Включить обезличивание",
                           state="normal" if c.status in ("on", "direct") else "disabled")
        self.target.set(TARGETS[c.target]["label"])
        for entry, value in ((self.address, c.address()), (self.port, str(c.port))):
            entry.config(state="normal")
            entry.delete(0, "end")
            entry.insert(0, value)
        self.address.config(state="readonly")
        self.sources.delete(0, "end")
        for s in c.sources():
            self.sources.insert("end", s)
        self.known.config(text=(c.busy + "\n" if c.busy else "") + f"Известных значений: {c.known_count()}")
        self.journal_on.set(c.journal_on)
        self.table.delete(*self.table.get_children())
        for e in list(c.journal):
            replaced = ", ".join(f"{n} {k}" for k, n in sorted(e.replaced.items())) or "—"
            self.table.insert("", "end", values=(e.at, e.transport, e.status, replaced))
        if self.tray is not None:
            self.tray.update(c.status)

    # -- window and tray -----------------------------------------------------------

    def hide(self) -> None:
        if self.tray is None:  # no tray (not Windows): closing the window quits
            return self.quit()
        self.root.withdraw()

    def show(self) -> None:
        self.root.after(0, lambda: (self.root.deiconify(), self.root.lift(), self.root.focus_force()))

    def quit(self) -> None:
        self.core.stop_for_exit()
        if self.tray is not None:
            self.tray.stop()
        self.root.after(0, self.root.destroy)

    def run(self) -> None:
        if sys.platform == "win32":
            from .tray import Tray
            try:
                self.tray = Tray(self)
            except Exception:
                self.tray = None
        threading.Thread(target=self.core.load, daemon=True).start()
        self.dirty.set()
        self.root.mainloop()
