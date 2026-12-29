"""Reusable widgets and tree helpers."""
from __future__ import annotations

import queue
import uuid
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from ..storage.store import DataStore
from ..text import normalize_text


def _gender_label(value: str) -> str:
    return "FEMMINILE" if str(value or "").upper() == "F" else "MASCHILE"


def _competition_hierarchy(comp: dict) -> tuple[str, ...]:
    """Gerarchia UI: Nazionali separati dalle Regioni, mai duplicati territorialmente."""
    if str(comp.get("catalog_origin", "")) == "FIP":
        region = str(comp.get("source_region", "") or "").strip()
        params = comp.get("fip_params", {}) if isinstance(comp.get("fip_params"), dict) else {}
        group = str(params.get("group", ""))
        gender = _gender_label(str(comp.get("source_gender", "")))
        if normalize_text(region) in {"nazionale", "nazionali"} or group.startswith("campionati-nazionali"):
            return ("NAZIONALI", gender)
        return ("REGIONI", (region or "REGIONE NON SPECIFICATA").upper(), gender)
    return ("MANUALI / COMPATIBILITÀ",)


def _tree_group_id(path: tuple[str, ...]) -> str:
    return "grp_" + uuid.uuid5(uuid.NAMESPACE_URL, "gapmb://" + "/".join(path)).hex


def _ensure_tree_path(tree: ttk.Treeview, cache: dict[tuple[str, ...], str], path: tuple[str, ...]) -> str:
    parent = ""
    for depth in range(1, len(path) + 1):
        partial = path[:depth]
        iid = cache.get(partial)
        if iid is None:
            iid = _tree_group_id(partial)
            cache[partial] = iid
            tree.insert(parent, "end", iid=iid, text=partial[-1], values=("",) * len(tree["columns"]), open=True, tags=("catalog_group",))
        parent = iid
    return parent


class UILog:
    """Thread-safe log view fed through a queue."""
    def __init__(self, text_widget: tk.Text, store: DataStore):
        self.text = text_widget
        self.store = store
        self.q: queue.Queue[tuple[str, str]] = queue.Queue()

    def enqueue(self, level: str, msg: str) -> None:
        """Queue a message from any thread."""
        self.q.put((level, msg))

    def append(self, level: str, msg: str) -> None:
        """Write a message to the widget; Tk thread only."""
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] {level:<5} {msg}\n"
        self.text.configure(state="normal")
        self.text.insert("end", line)
        self.text.see("end")
        self.text.configure(state="disabled")
        try:
            with self.store.log_path.open("a", encoding="utf-8") as f:
                f.write(datetime.now().strftime("%Y-%m-%d ") + line)
        except Exception:
            pass

    def pump(self) -> None:
        """Drain the queue into the widget."""
        while True:
            try:
                level, msg = self.q.get_nowait()
            except queue.Empty:
                break
            self.append(level, msg)

    def clear(self) -> None:
        """Empty the log."""
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def copy_all(self, root: tk.Misc) -> None:
        """Copy the log to the clipboard."""
        content = self.text.get("1.0", "end").strip()
        root.clipboard_clear()
        root.clipboard_append(content)


class ScrollableFrame(ttk.Frame):
    """Frame with a vertically scrollable inner area."""
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.canvas = tk.Canvas(self, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window_id, width=e.width))

        # Scorrimento naturale con rotellina solo quando il puntatore è sopra il riquadro.
        # Evita il classico comportamento Tk che cattura la rotellina anche fuori dalla lista.
        def _wheel(event):
            delta = 0
            if getattr(event, "delta", 0):
                delta = -1 if event.delta > 0 else 1
                if abs(event.delta) >= 120:
                    delta = int(-event.delta / 120)
            elif getattr(event, "num", None) == 4:
                delta = -1
            elif getattr(event, "num", None) == 5:
                delta = 1
            if delta:
                self.canvas.yview_scroll(delta * 3, "units")
                return "break"
            return None

        def _bind_wheel(_event):
            self.canvas.bind_all("<MouseWheel>", _wheel)
            self.canvas.bind_all("<Button-4>", _wheel)
            self.canvas.bind_all("<Button-5>", _wheel)

        def _unbind_wheel(_event):
            self.canvas.unbind_all("<MouseWheel>")
            self.canvas.unbind_all("<Button-4>")
            self.canvas.unbind_all("<Button-5>")

        self.canvas.bind("<Enter>", _bind_wheel)
        self.canvas.bind("<Leave>", _unbind_wheel)
        self.inner.bind("<Enter>", _bind_wheel)
        self.inner.bind("<Leave>", _unbind_wheel)
