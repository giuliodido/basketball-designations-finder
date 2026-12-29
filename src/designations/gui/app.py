"""Main window."""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from datetime import datetime, timezone
from tkinter import ttk, messagebox, filedialog

from ..demo import DemoContext
from ..exporter.files import export_assignments, sanitize_filename
from ..filters.results import filter_assignments
from ..scraper.client import make_client_factory
from ..dates import parse_search_period, period_label
from ..exporter.story import story_text
from .competition_editor import CompetitionEditor
from .help import HelpWindows
from .people_manager import PeopleManager
from .settings import SettingsWindow
from .theme import APP_TITLE, APP_VERSION, AUTHOR_CREDIT, IS_MACOS, UI_BASE_SIZE, UI_FONT, UI_FONT_SEMIBOLD
from .widgets import UILog
from ..models import Assignment
from ..scraper.catalog import catalog_needs_sync, sync_fip_catalog
from ..scraper.search import search_assignments
from ..storage.store import DataStore
from ..text import normalize_text


class MainApp(HelpWindows, tk.Tk):
    """Main window: search controls, results table and diagnostics."""
    def __init__(self, store: DataStore | None = None, demo: DemoContext | None = None):
        super().__init__()
        self.demo = demo
        self.title(APP_TITLE + (" [DEMO - dati fittizi]" if demo else ""))
        self.geometry("1380x830" if IS_MACOS else "1540x900")
        self.minsize(1100 if IS_MACOS else 1220, 680 if IS_MACOS else 720)
        self.configure(bg="#f3f6fa")
        self.store = store or DataStore()
        self.data = self.store.load()
        self.assignments: list[Assignment] = []
        self.visible_assignments: list[Assignment] = []
        self.current_search_kind: str | None = None
        self.search_running = False
        self.log_visible = False
        self.worker_queue: queue.Queue[tuple] = queue.Queue()
        self._setup_style()
        self._build_ui()
        self.refresh_counts()
        self.after(100, self._pump_worker)
        if not demo:
            self.after(1600, self._maybe_auto_sync_catalog)
        if IS_MACOS:
            self.bind_all("<Command-q>", lambda _e: self.destroy())
            self.bind_all("<Command-w>", lambda _e: self.destroy())
            # Integra Informazioni/Manuale/Uscita nel menu applicazione nativo di Tk su macOS.
            try:
                self.createcommand("tk::mac::ShowAbout", self.open_about)
                self.createcommand("tk::mac::ShowHelp", self.open_manual)
                self.createcommand("tk::mac::Quit", self.destroy)
            except tk.TclError:
                pass

    def _maybe_auto_sync_catalog(self):
        """Aggiorna in background un catalogo già inizializzato quando è scaduto."""
        meta=self.data.get("fip_catalog",{}) if isinstance(self.data.get("fip_catalog"),dict) else {}
        try:
            schema = int(meta.get("schema_version", 0) or 0)
        except Exception:
            schema = 0
        # Le migrazioni di schema vengono sincronizzate in modo deterministico
        # all'inizio della prima ricerca UdC; evitiamo due sync concorrenti.
        if schema < 3:
            return
        last=str(meta.get("last_sync_utc","") or "")
        try: hours=float(self.data.get("settings",{}).get("catalog_auto_sync_hours",168))
        except Exception: hours=168
        if not last or hours<=0 or self.search_running:
            return
        try:
            from datetime import timezone
            last_dt=datetime.fromisoformat(last.replace("Z","+00:00"))
            if last_dt.tzinfo is None: last_dt=last_dt.replace(tzinfo=timezone.utc)
            age=(datetime.now(timezone.utc)-last_dt).total_seconds()/3600
        except Exception:
            age=hours+1
        if age<hours:
            return
        self.status_var.set("Aggiornamento automatico catalogo FIP in background...")
        snapshot=json.loads(json.dumps(self.data)); settings=dict(snapshot.get("settings",{}))
        def worker():
            try:
                updated,stats=sync_fip_catalog(snapshot,timeout_seconds=float(settings.get("timeout_seconds",20)),request_delay_seconds=float(settings.get("request_delay_seconds",0.2)))
                self.worker_queue.put(("catalog_auto_done",updated,stats))
            except Exception as exc:
                self.worker_queue.put(("catalog_auto_error",f"{type(exc).__name__}: {exc}"))
        threading.Thread(target=worker,daemon=True).start()

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.option_add("*Font", (UI_FONT, UI_BASE_SIZE))
        style.configure("App.TFrame", background="#f3f6fa")
        style.configure("Card.TFrame", background="#ffffff", relief="flat")
        style.configure("Header.TFrame", background="#102a43")
        style.configure("HeaderTitle.TLabel", background="#102a43", foreground="#ffffff", font=(UI_FONT_SEMIBOLD, 20, "bold" if IS_MACOS else "normal"))
        style.configure("HeaderSub.TLabel", background="#102a43", foreground="#cbd8e6", font=(UI_FONT, 9))
        style.configure("Title.TLabel", background="#ffffff", foreground="#102a43", font=(UI_FONT_SEMIBOLD, 12, "bold" if IS_MACOS else "normal"))
        style.configure("Section.TLabel", background="#ffffff", foreground="#17324a", font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"))
        style.configure("Muted.TLabel", background="#ffffff", foreground="#66788a", font=(UI_FONT, 9))
        style.configure("Status.TLabel", background="#f3f6fa", foreground="#43566b", font=(UI_FONT, 9))
        style.configure("Credit.TLabel", background="#f3f6fa", foreground="#52697f", font=(UI_FONT_SEMIBOLD, 9, "bold" if IS_MACOS else "normal"))
        style.configure("CreditLink.TLabel", background="#f3f6fa", foreground="#1769aa", font=(UI_FONT, 9, "underline"))
        style.configure("AboutLink.TLabel", background="#ffffff", foreground="#1769aa", font=(UI_FONT, 9, "underline"))
        style.configure("Count.TLabel", background="#ffffff", foreground="#2a4f72", font=(UI_FONT_SEMIBOLD, 9, "bold" if IS_MACOS else "normal"))

        style.configure("Accent.TButton", background="#1769aa", foreground="#ffffff", font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"), padding=(15, 9), borderwidth=0)
        style.map("Accent.TButton", background=[("active", "#125a94"), ("pressed", "#0f4f82"), ("disabled", "#9eb5c9")], foreground=[("disabled", "#eef3f8")])
        style.configure("Udc.TButton", background="#0f766e", foreground="#ffffff", font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"), padding=(15, 9), borderwidth=0)
        style.map("Udc.TButton", background=[("active", "#0d665f"), ("pressed", "#0b5953"), ("disabled", "#9fbfbc")], foreground=[("disabled", "#eef3f8")])
        style.configure("Toolbar.TButton", background="#f8fafc", foreground="#18364f", padding=(10, 7), borderwidth=1)
        style.map("Toolbar.TButton", background=[("active", "#eaf1f7"), ("pressed", "#dce8f2")])
        style.configure("Small.TButton", background="#f8fafc", foreground="#334155", padding=(7, 5), borderwidth=1)
        style.map("Small.TButton", background=[("active", "#eef2f7"), ("pressed", "#e2e8f0")])

        style.configure("Treeview", rowheight=32, background="#ffffff", fieldbackground="#ffffff", foreground="#243746", borderwidth=0)
        style.configure("Treeview.Heading", background="#eaf0f6", foreground="#17324a", font=(UI_FONT_SEMIBOLD, 9, "bold" if IS_MACOS else "normal"), relief="flat", padding=(7, 8))
        style.map("Treeview", background=[("selected", "#d8eaf8")], foreground=[("selected", "#102a43")])
        style.configure("TNotebook", background="#f3f6fa", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(15, 8), font=(UI_FONT_SEMIBOLD, 9, "bold" if IS_MACOS else "normal"))
        style.configure("Horizontal.TProgressbar", troughcolor="#dfe8f0", background="#1f8a55")

        # Scrollbar più moderna/leggibile rispetto a quella standard di Tk.
        style.configure(
            "Modern.Vertical.TScrollbar",
            gripcount=0, background="#c8d3df", darkcolor="#c8d3df", lightcolor="#c8d3df",
            troughcolor="#f1f5f9", bordercolor="#f1f5f9", arrowcolor="#64748b",
            relief="flat", borderwidth=0, arrowsize=13, width=15,
        )
        style.map("Modern.Vertical.TScrollbar", background=[("active", "#9fb0c1"), ("pressed", "#8497aa")])
        style.configure(
            "Modern.Horizontal.TScrollbar",
            gripcount=0, background="#c8d3df", darkcolor="#c8d3df", lightcolor="#c8d3df",
            troughcolor="#f1f5f9", bordercolor="#f1f5f9", arrowcolor="#64748b",
            relief="flat", borderwidth=0, arrowsize=13, width=15,
        )
        style.map("Modern.Horizontal.TScrollbar", background=[("active", "#9fb0c1"), ("pressed", "#8497aa")])

    def _build_ui(self):
        header = ttk.Frame(self, style="Header.TFrame", padding=(18, 13))
        header.pack(fill="x")
        title_box = ttk.Frame(header, style="Header.TFrame")
        title_box.pack(side="left")
        ttk.Label(title_box, text="REGIONAL BASKETBALL DESIGNATIONS FINDER", style="HeaderTitle.TLabel").pack(anchor="w")
        ttk.Label(title_box, text="Designazioni FIP • Arbitri e Ufficiali di Campo", style="HeaderSub.TLabel").pack(anchor="w", pady=(1, 0))
        ttk.Label(header, text=f"v{APP_VERSION}", style="HeaderSub.TLabel").pack(side="right", anchor="n", pady=(5, 0))

        controls = ttk.Frame(self, style="Card.TFrame", padding=(15, 12))
        controls.pack(fill="x", padx=14, pady=(12, 10))
        controls.columnconfigure(0, weight=1)

        search_row = ttk.Frame(controls, style="Card.TFrame")
        search_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(search_row, text="Dal", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        today_value = datetime.now().strftime("%d-%m-%Y")
        self.date_from_var = tk.StringVar(value=self.demo.date_from if self.demo else today_value)
        self.date_to_var = tk.StringVar(value=self.demo.date_to if self.demo else today_value)
        self.date_from_entry = ttk.Entry(search_row, textvariable=self.date_from_var, width=13, font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"))
        self.date_from_entry.pack(side="left", padx=(0, 7), ipady=5)
        ttk.Label(search_row, text="Al", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.date_to_entry = ttk.Entry(search_row, textvariable=self.date_to_var, width=13, font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"))
        self.date_to_entry.pack(side="left", padx=(0, 7), ipady=5)
        def set_today_period():
            value = datetime.now().strftime("%d-%m-%Y")
            self.date_from_var.set(value); self.date_to_var.set(value)
        ttk.Button(search_row, text="Oggi", style="Toolbar.TButton", command=set_today_period).pack(side="left", padx=(0, 10))

        self.search_ref_btn = ttk.Button(search_row, text="CERCA ARBITRI", style="Accent.TButton", command=lambda: self.start_search("ARBITRO"))
        self.search_ref_btn.pack(side="left", padx=(0, 7))
        self.search_udc_btn = ttk.Button(search_row, text="CERCA UFFICIALI DI CAMPO", style="Udc.TButton", command=lambda: self.start_search("UDC"))
        self.search_udc_btn.pack(side="left", padx=(0, 12))

        self.count_label = ttk.Label(search_row, text="", style="Count.TLabel")
        self.count_label.pack(side="right", padx=(12, 0))

        ttk.Separator(controls, orient="horizontal").grid(row=1, column=0, sticky="ew", pady=(10, 9))
        tools = ttk.Frame(controls, style="Card.TFrame")
        tools.grid(row=2, column=0, sticky="ew")
        ttk.Button(tools, text="Lista arbitri", style="Toolbar.TButton", command=lambda: self.open_people("ARBITRO")).pack(side="left", padx=(0, 4))
        ttk.Button(tools, text="Lista ufficiali di campo", style="Toolbar.TButton", command=lambda: self.open_people("UDC")).pack(side="left", padx=4)
        ttk.Button(tools, text="Campionati", style="Toolbar.TButton", command=self.open_competitions).pack(side="left", padx=4)
        ttk.Button(tools, text="Impostazioni", style="Toolbar.TButton", command=self.open_settings).pack(side="left", padx=4)
        ttk.Button(tools, text="Manuale", style="Toolbar.TButton", command=self.open_manual).pack(side="left", padx=4)
        self.diag_btn = ttk.Button(tools, text="Diagnostica", style="Toolbar.TButton", command=self.toggle_diagnostics)
        self.diag_btn.pack(side="left", padx=4)
        ttk.Button(tools, text="Informazioni", style="Toolbar.TButton", command=self.open_about).pack(side="left", padx=4)
        ttk.Label(
            tools,
            text="Le due ricerche sono separate perché FIP tratta arbitri e UdC in modo diverso.",
            style="Muted.TLabel",
        ).pack(side="right", padx=(12, 0))

        main_card = ttk.Frame(self, style="Card.TFrame", padding=(10, 10))
        main_card.pack(fill="both", expand=True, padx=14, pady=(0, 9))
        self.notebook = ttk.Notebook(main_card)
        self.notebook.pack(fill="both", expand=True)

        found = ttk.Frame(self.notebook, style="Card.TFrame")
        missing = ttk.Frame(self.notebook, style="Card.TFrame")
        incomplete = ttk.Frame(self.notebook, style="Card.TFrame")
        self.notebook.add(found, text="Designazioni trovate")
        self.notebook.add(missing, text="Senza designazione")
        self.notebook.add(incomplete, text="Verifica incompleta")

        found.columnconfigure(0, weight=1)
        found.rowconfigure(1, weight=1)

        # Barra filtro LOCALE: viene mostrata solo quando esistono risultati.
        self.filter_bar = ttk.Frame(found, style="Card.TFrame", padding=(4, 2, 4, 8))
        self.filter_bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.filter_bar.columnconfigure(1, weight=1)
        self.results_caption_var = tk.StringVar(value="")
        ttk.Label(self.filter_bar, textvariable=self.results_caption_var, style="Section.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 16))
        filter_box = ttk.Frame(self.filter_bar, style="Card.TFrame")
        filter_box.grid(row=0, column=1, sticky="e")
        ttk.Label(filter_box, text="Filtra questi risultati:", style="Muted.TLabel").pack(side="left", padx=(0, 7))
        self.result_filter_var = tk.StringVar(value="")
        self.result_filter_entry = ttk.Entry(filter_box, textvariable=self.result_filter_var, width=34)
        self.result_filter_entry.pack(side="left", ipady=4)
        self.result_filter_entry.bind("<KeyRelease>", lambda _e: self._render_results())
        ttk.Button(filter_box, text="Pulisci", style="Small.TButton", command=self._clear_result_filter).pack(side="left", padx=(6, 0))
        self.filter_bar.grid_remove()

        cols = ("group", "name", "role", "date", "game", "venue", "time")
        self.tree = ttk.Treeview(found, columns=cols, show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="Categoria / campionato")
        self.tree.column("#0", width=340, minwidth=180, stretch=False)
        heads = {
            "group": "Gruppo", "name": "Persona", "role": "Ruolo", "date": "Data",
            "game": "Partita", "venue": "Campo / indirizzo completo", "time": "Ora",
        }
        widths = {"group": 145, "name": 165, "role": 108, "date": 120, "game": 300, "venue": 430, "time": 65}
        for c in cols:
            self.tree.heading(c, text=heads[c])
            self.tree.column(c, width=widths[c], minwidth=60, anchor="center" if c in {"date", "time"} else "w", stretch=(c in {"game", "venue"}))
        self.tree.tag_configure("category", background="#e7eef6", foreground="#102a43", font=(UI_FONT_SEMIBOLD, 10, "bold" if IS_MACOS else "normal"))
        self.tree.tag_configure("row_even", background="#ffffff")
        self.tree.tag_configure("row_odd", background="#f8fbfd")
        self.tree.bind("<<TreeviewSelect>>", self._update_detail_panel)
        self.tree.bind("<Double-1>", lambda e: self.copy_selected())

        y = ttk.Scrollbar(found, orient="vertical", command=self.tree.yview, style="Modern.Vertical.TScrollbar")
        x = ttk.Scrollbar(found, orient="horizontal", command=self.tree.xview, style="Modern.Horizontal.TScrollbar")
        self.tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        y.grid(row=1, column=1, sticky="ns")
        x.grid(row=2, column=0, sticky="ew")

        details = ttk.Frame(found, style="Card.TFrame", padding=(10, 9))
        details.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 2))
        details.columnconfigure(1, weight=1)
        ttk.Label(details, text="DETTAGLI", style="Muted.TLabel").grid(row=0, column=0, sticky="nw", padx=(0, 12))
        self.detail_title = tk.StringVar(value="Esegui una ricerca per visualizzare le designazioni.")
        self.detail_meta = tk.StringVar(value="")
        self.detail_address = tk.StringVar(value="")
        detail_text = ttk.Frame(details, style="Card.TFrame")
        detail_text.grid(row=0, column=1, sticky="ew")
        ttk.Label(detail_text, textvariable=self.detail_title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(detail_text, textvariable=self.detail_meta, style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        ttk.Label(detail_text, textvariable=self.detail_address, style="Muted.TLabel", wraplength=1100, justify="left").pack(anchor="w", pady=(3, 0))

        actions = ttk.Frame(found, style="Card.TFrame")
        actions.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(actions, text="Copia selezionate", style="Toolbar.TButton", command=self.copy_selected).pack(side="left", padx=(0, 5))
        ttk.Button(actions, text="Copia risultati per Instagram", style="Toolbar.TButton", command=self.copy_all).pack(side="left", padx=5)
        ttk.Button(actions, text="Esporta CSV", style="Toolbar.TButton", command=self.export_csv).pack(side="left", padx=5)
        ttk.Button(actions, text="Esporta JSON", style="Toolbar.TButton", command=self.export_json).pack(side="left", padx=5)

        missing.columnconfigure(0, weight=1)
        missing.rowconfigure(0, weight=1)
        self.missing_tree = ttk.Treeview(missing, columns=("group", "name", "filter"), show="headings")
        for c, h, w in [
            ("group", "Gruppo", 240), ("name", "Persona", 260), ("filter", "Campionati selezionati", 650)
        ]:
            self.missing_tree.heading(c, text=h)
            self.missing_tree.column(c, width=w, anchor="w")
        my = ttk.Scrollbar(missing, orient="vertical", command=self.missing_tree.yview, style="Modern.Vertical.TScrollbar")
        self.missing_tree.configure(yscrollcommand=my.set)
        self.missing_tree.grid(row=0, column=0, sticky="nsew")
        my.grid(row=0, column=1, sticky="ns")

        incomplete.columnconfigure(0, weight=1)
        incomplete.rowconfigure(1, weight=1)
        ttk.Label(
            incomplete,
            text="Queste persone NON sono dichiarate senza designazione: una o più sorgenti FIP non sono state verificate con certezza.",
            style="Muted.TLabel", wraplength=1200, justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 5))
        self.incomplete_tree = ttk.Treeview(incomplete, columns=("group", "name", "filter"), show="headings")
        for c, h, w in [
            ("group", "Gruppo", 240), ("name", "Persona", 260), ("filter", "Campionati selezionati", 650)
        ]:
            self.incomplete_tree.heading(c, text=h)
            self.incomplete_tree.column(c, width=w, anchor="w")
        iy = ttk.Scrollbar(incomplete, orient="vertical", command=self.incomplete_tree.yview, style="Modern.Vertical.TScrollbar")
        self.incomplete_tree.configure(yscrollcommand=iy.set)
        self.incomplete_tree.grid(row=1, column=0, sticky="nsew")
        iy.grid(row=1, column=1, sticky="ns")

        self.log_container = ttk.Frame(self, style="Card.TFrame", padding=(10, 9))
        log_head = ttk.Frame(self.log_container, style="Card.TFrame")
        log_head.pack(fill="x")
        ttk.Label(log_head, text="Diagnostica FIP", style="Title.TLabel").pack(side="left")
        ttk.Label(log_head, text="Nascosta normalmente: aprila solo se una ricerca non torna.", style="Muted.TLabel").pack(side="left", padx=(10, 0))
        ttk.Button(log_head, text="Copia log", style="Toolbar.TButton", command=lambda: self.log.copy_all(self)).pack(side="right", padx=2)
        ttk.Button(log_head, text="Pulisci", style="Toolbar.TButton", command=lambda: self.log.clear()).pack(side="right", padx=2)
        self.log_text = tk.Text(
            self.log_container, wrap="word", height=9, state="disabled", font=("Cascadia Mono", 9),
            bg="#f7f9fc", fg="#243746", insertbackground="#243746", relief="flat", padx=8, pady=8,
        )
        self.log_text.pack(fill="both", expand=True, pady=(7, 0))
        self.log = UILog(self.log_text, self.store)
        self.log.append("INFO", "Applicazione avviata. La diagnostica resta nascosta finché non viene richiesta.")

        self.bottom = ttk.Frame(self, style="App.TFrame", padding=(14, 0, 14, 10))
        self.bottom.pack(fill="x")
        self.bottom.columnconfigure(0, weight=1)
        self.bottom.columnconfigure(1, weight=0)
        self.bottom.columnconfigure(2, weight=1)
        self.status_var = tk.StringVar(value="Pronto.")
        ttk.Label(self.bottom, textvariable=self.status_var, style="Status.TLabel").grid(row=0, column=0, sticky="w")

        ttk.Label(self.bottom, text=AUTHOR_CREDIT, style="Credit.TLabel").grid(row=0, column=1, padx=18)

        self.progress = ttk.Progressbar(self.bottom, mode="determinate", length=300, style="Horizontal.TProgressbar")
        self.progress.grid(row=0, column=2, sticky="e")

    def toggle_diagnostics(self):
        """Show or hide the diagnostics log."""
        if self.log_visible:
            self.log_container.pack_forget()
            self.log_visible = False
            self.diag_btn.configure(text="Diagnostica")
        else:
            self.log_container.pack(fill="x", padx=14, pady=(0, 9), before=self.bottom)
            self.log_visible = True
            self.diag_btn.configure(text="Nascondi diagnostica")
            self.log_text.see("end")

    def refresh_counts(self):
        """Update the counters of active people."""
        a = sum(1 for p in self.data["people"] if p["kind"] == "ARBITRO" and p.get("active", True))
        u = sum(1 for p in self.data["people"] if p["kind"] == "UDC" and p.get("active", True))
        self.count_label.configure(text=f"Arbitri attivi: {a}   •   UdC attivi: {u}")

    def config_changed(self):
        """Reload settings after another window saved them."""
        self.data = self.store.load()
        self.refresh_counts()
        self.log.enqueue("INFO", "Configurazione aggiornata dall'interfaccia.")

    def open_people(self, kind):
        """Open the people list of one kind."""
        PeopleManager(self, self.store, self.data, kind, self.config_changed)

    def open_competitions(self):
        """Open the competition editor."""
        editor = CompetitionEditor(self, self.store, self.data, self.config_changed)
        if self.demo:
            editor.sync_btn.configure(state="disabled")

    def open_settings(self):
        """Open the settings window."""
        SettingsWindow(self, self.store, self.data, self.config_changed)

    def _set_search_buttons(self, enabled: bool, active_kind: str | None = None):
        state = "normal" if enabled else "disabled"
        self.search_ref_btn.configure(state=state, text="CERCA ARBITRI" if enabled or active_kind != "ARBITRO" else "RICERCA ARBITRI...")
        self.search_udc_btn.configure(state=state, text="CERCA UFFICIALI DI CAMPO" if enabled or active_kind != "UDC" else "RICERCA UDC...")

    def _client_factory(self, settings: dict):
        if self.demo:
            return self.demo.client_factory
        return make_client_factory(float(settings.get("cache_ttl_seconds", 0)), self.store.root / "cache")

    def start_search(self, kind: str):
        """Validate the period and run the search in a worker thread."""
        if self.search_running:
            return
        try:
            start_dt, end_dt = parse_search_period(self.date_from_var.get(), self.date_to_var.get())
        except ValueError as e:
            messagebox.showerror("Intervallo non valido", str(e), parent=self)
            return

        people = DataStore.people_as_objects(self.data)
        active_kind_people = [p for p in people if p.active and p.kind == kind]
        label = "arbitri" if kind == "ARBITRO" else "ufficiali di campo"
        if not active_kind_people:
            messagebox.showwarning("Lista vuota", f"Non ci sono {label} attivi nella relativa lista.", parent=self)
            return

        self.search_running = True
        self.current_search_kind = kind
        self._set_search_buttons(False, kind)
        self.progress["value"] = 0
        self.status_var.set(f"Avvio ricerca {label} su FIP...")
        self.assignments = []
        self.visible_assignments = []
        self.result_filter_var.set("")
        self.filter_bar.grid_remove()
        self._clear_results()
        self.log.clear()
        self.log.append("INFO", f"Ricerca {'ARBITRI' if kind == 'ARBITRO' else 'UDC'} richiesta per {period_label(start_dt, end_dt)}.")
        self.detail_title.set("Ricerca in corso...")
        self.detail_meta.set("")
        self.detail_address.set("")

        date_from = self.date_from_var.get().strip()
        date_to = self.date_to_var.get().strip()
        snapshot = json.loads(json.dumps(self.data))
        settings = dict(snapshot.get("settings", {}))

        def log_cb(level, msg):
            self.worker_queue.put(("log", level, msg))

        def progress_cb(done, total, msg):
            self.worker_queue.put(("progress", done, total, msg))

        def worker():
            try:
                working = snapshot
                # Gli UdC dipendono dal catalogo perché FIP non consente la ricerca
                # diretta per cognome. Se il catalogo è vecchio/non inizializzato
                # lo sincronizziamo PRIMA della ricerca, evitando di cercare su una mappa
                # incompleta mentre un auto-sync lavora in background.
                if kind == "UDC" and not self.demo and catalog_needs_sync(working):
                    log_cb("INFO", "Catalogo FIP da aggiornare: sincronizzazione preventiva prima della ricerca UdC...")
                    try:
                        updated, stats = sync_fip_catalog(
                            working,
                            timeout_seconds=float(settings.get("timeout_seconds", 20)),
                            request_delay_seconds=float(settings.get("request_delay_seconds", 0.2)),
                            log=log_cb, progress=progress_cb,
                            client_factory=self._client_factory(settings),
                        )
                        working = updated
                        self.worker_queue.put(("catalog_search_synced", updated, stats))
                        log_cb("INFO", f"Catalogo aggiornato prima della ricerca UdC: {stats.competitions} categorie FIP / {stats.sources} sorgenti.")
                    except Exception as exc:
                        # Non blocchiamo una ricerca che può ancora funzionare col catalogo
                        # locale, ma rendiamo il problema esplicito nel log.
                        log_cb("WARN", f"Sincronizzazione preventiva catalogo non riuscita: {type(exc).__name__}: {exc}. Proseguo con il catalogo locale.")

                people_work = DataStore.people_as_objects(working)
                comps = json.loads(json.dumps(working.get("competitions", [])))
                groups = json.loads(json.dumps(working.get("groups", {})))
                result = search_assignments(
                    date_from, people_work, comps, groups,
                    float(settings.get("timeout_seconds", 20)),
                    0.0 if self.demo else float(settings.get("request_delay_seconds", 0.5)),
                    log=log_cb, progress=progress_cb, person_kind=kind, end_date_str=date_to,
                    client_factory=self._client_factory(settings),
                )
                self.worker_queue.put(("done", kind, result))
            except Exception as exc:
                self.worker_queue.put(("fatal", kind, f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def _pump_worker(self):
        self.log.pump()
        while True:
            try:
                item = self.worker_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "log":
                self.log.append(item[1], item[2])
            elif kind == "progress":
                _, done, total, msg = item
                self.progress["maximum"] = max(1, total)
                self.progress["value"] = done
                self.status_var.set(msg)
            elif kind == "catalog_search_synced":
                _, updated, stats = item
                self.store.save(updated)
                self.data.clear(); self.data.update(updated)
                self.refresh_counts()
                self.log.append("INFO", f"Catalogo FIP salvato: {stats.competitions} categorie / {stats.sources} sorgenti.")
            elif kind == "done":
                self.finish_search(item[2], item[1])
            elif kind == "fatal":
                self.search_running = False
                self._set_search_buttons(True)
                self.status_var.set("Errore nella ricerca.")
                self.log.append("ERROR", item[2])
                if not self.log_visible:
                    self.toggle_diagnostics()
                messagebox.showerror("Errore", item[2], parent=self)
            elif kind == "catalog_auto_done":
                _, updated, stats = item
                self.store.save(updated); self.data = self.store.load(); self.refresh_counts()
                self.status_var.set(f"Catalogo FIP aggiornato automaticamente: {stats.new_competitions} nuove categorie rilevate.")
                self.log.append("INFO", f"Auto-sync catalogo: {stats.sources} sorgenti, {stats.competitions} categorie, {stats.new_competitions} nuove.")
            elif kind == "catalog_auto_error":
                self.status_var.set("Catalogo FIP: aggiornamento automatico non riuscito; il programma resta utilizzabile.")
                self.log.append("WARN", "Auto-sync catalogo non riuscito: " + item[1])
        self.after(100, self._pump_worker)

    def _clear_results(self):
        for t in (self.tree, self.missing_tree, self.incomplete_tree):
            for x in t.get_children():
                t.delete(x)

    def finish_search(self, result, kind: str):
        """Display the worker result on the Tk thread."""
        self.search_running = False
        self._set_search_buttons(True)
        self.current_search_kind = kind
        self.assignments = result.assignments
        self.visible_assignments = list(self.assignments)
        self.progress["value"] = self.progress["maximum"]

        comp_names = {c["id"]: c["name"] for c in self.data["competitions"]}
        for p in result.missing_people:
            filt = ("Tutte le regioni + Nazionale" if "*" in p.territories else ", ".join(p.territories)) if p.kind == "UDC" and p.territories else ("Tutti" if p.all_competitions else ", ".join(comp_names.get(x, x) for x in p.competition_ids))
            self.missing_tree.insert("", "end", values=(p.group, p.display_name, filt))
        for p in getattr(result, "incomplete_people", []):
            filt = ("Tutte le regioni + Nazionale" if "*" in p.territories else ", ".join(p.territories)) if p.kind == "UDC" and p.territories else ("Tutti" if p.all_competitions else ", ".join(comp_names.get(x, x) for x in p.competition_ids))
            self.incomplete_tree.insert("", "end", values=(p.group, p.display_name, filt))

        label = "Arbitri" if kind == "ARBITRO" else "Ufficiali di Campo"
        try:
            p_start, p_end = parse_search_period(self.date_from_var.get(), self.date_to_var.get())
            selected_period = period_label(p_start, p_end)
        except ValueError:
            selected_period = f"{self.date_from_var.get().strip()} → {self.date_to_var.get().strip()}"
        if result.assignments:
            self.results_caption_var.set(f"{label} • {selected_period} • {len(result.assignments)} designazione/i")
            self.filter_bar.grid()
            self._render_results()
            inc = len(getattr(result, "incomplete_people", []))
            self.status_var.set(f"Trovate {len(result.assignments)} designazioni • Senza designazione verificata: {len(result.missing_people)} • Verifica incompleta: {inc}")
            self.notebook.select(0)
        else:
            self.filter_bar.grid_remove()
            self.detail_title.set(f"Nessuna designazione {label.lower()} trovata nel periodo selezionato.")
            self.detail_meta.set("Se il risultato non ti torna, apri Diagnostica dalla barra in alto.")
            self.detail_address.set("")
            inc = len(getattr(result, "incomplete_people", []))
            if inc:
                self.status_var.set(f"Nessuna designazione certa • {inc} persona/e con verifica incompleta. Apri Diagnostica.")
                self.notebook.select(2)
            else:
                self.status_var.set("Nessuna designazione trovata nei campionati selezionati.")

        for w in result.warnings:
            self.log.append("WARN", w)

    def _render_results(self):
        # Pulisce solo la tabella risultati; la lista 'senza designazione' resta intatta.
        for x in self.tree.get_children():
            self.tree.delete(x)

        query = self.result_filter_var.get().strip()
        self.visible_assignments = filter_assignments(self.assignments, query)

        comp_order = [str(c.get("id")) for c in self.data.get("competitions", [])]
        grouped: dict[str, list[tuple[int, Assignment]]] = {}
        for idx, a in enumerate(self.assignments):
            if a not in self.visible_assignments:
                continue
            grouped.setdefault(a.competition_id, []).append((idx, a))

        ordered_ids = [cid for cid in comp_order if cid in grouped] + [cid for cid in grouped if cid not in comp_order]
        row_num = 0
        for cid in ordered_ids:
            items = grouped[cid]
            cname = items[0][1].competition_name
            parent_iid = f"cat::{cid}"
            self.tree.insert("", "end", iid=parent_iid, text=f"{cname}   ({len(items)})", open=True, tags=("category",), values=("", "", "", "", "", "", ""))
            for idx, a in items:
                venue = a.game.field or a.game.city
                tag = "row_even" if row_num % 2 == 0 else "row_odd"
                self.tree.insert(
                    parent_iid, "end", iid=f"a{idx}", text="",
                    tags=(tag,),
                    values=(
                        a.person.group, a.person.display_name, a.role, a.game.date_text,
                        f"{a.game.home} - {a.game.away}", venue, a.game.time_text,
                    ),
                )
                row_num += 1

        total = len(self.assignments)
        visible = len(self.visible_assignments)
        if query:
            self.status_var.set(f"Filtro locale: {visible} di {total} designazioni visibili.")
        elif total:
            self.status_var.set(f"{total} designazioni visualizzate, divise per campionato.")

        children = []
        for parent in self.tree.get_children(""):
            children.extend(self.tree.get_children(parent))
        if children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])
            self.tree.see(children[0])
            self._update_detail_panel()
        else:
            self.detail_title.set("Nessun risultato corrisponde al filtro locale.")
            self.detail_meta.set("Pulisci il filtro per rivedere tutte le designazioni già trovate.")
            self.detail_address.set("")

    def _clear_result_filter(self):
        self.result_filter_var.set("")
        self._render_results()
        self.result_filter_entry.focus_set()

    def _update_detail_panel(self, _event=None):
        selected = self._selected_assignments()
        if not selected:
            # Se è stata selezionata una riga categoria non sovrascriviamo i dettagli.
            return
        a = selected[0]
        self.detail_title.set(f"{a.person.display_name} • {a.role} • {a.game.time_text}")
        self.detail_meta.set(f"{a.game.date_text}   |   {a.game.home}  —  {a.game.away}   |   {a.competition_name}")
        full_address = a.game.field or "Campo non indicato da FIP"
        self.detail_address.set(f"Campo di gioco: {full_address}")

    def _selected_assignments(self):
        inds = []
        for iid in self.tree.selection():
            if iid.startswith("a"):
                try:
                    inds.append(int(iid[1:]))
                except ValueError:
                    pass
        return [self.assignments[i] for i in inds if 0 <= i < len(self.assignments)]

    def _copy_texts(self, arr):
        if not arr:
            messagebox.showinfo("Nessun dato", "Non ci sono designazioni da copiare.", parent=self)
            return
        try:
            p_start, p_end = parse_search_period(self.date_from_var.get(), self.date_to_var.get())
            include_date = p_start.date() != p_end.date()
        except ValueError:
            include_date = True
        txt = "\n\n".join(story_text(a, include_date=include_date) for a in arr)
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.status_var.set(f"Copiate {len(arr)} designazioni negli appunti.")

    def copy_selected(self):
        """Copy the text blocks of the selected rows."""
        self._copy_texts(self._selected_assignments())

    def copy_all(self):
        # Se l'utente ha applicato un filtro locale, copia ciò che vede; altrimenti tutto.
        """Copy the text blocks of the visible rows."""
        self._copy_texts(self.visible_assignments if self.result_filter_var.get().strip() else self.assignments)

    def export_csv(self):
        """Export the results to CSV."""
        self._export(".csv", "CSV")

    def export_json(self):
        """Export the results to JSON."""
        self._export(".json", "JSON")

    def _export(self, suffix: str, label: str):
        if not self.assignments:
            messagebox.showinfo("Nessun dato", "Non ci sono designazioni da esportare.", parent=self)
            return
        prefix = "arbitri" if self.current_search_kind == "ARBITRO" else "udc"
        period = f"{self.date_from_var.get().strip()}_al_{self.date_to_var.get().strip()}"
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=suffix, filetypes=[(label, f"*{suffix}")],
            initialfile=sanitize_filename(f"designazioni_{prefix}_{period.replace('/', '-')}{suffix}"),
        )
        if not path:
            return
        try:
            written = export_assignments(self.assignments, path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Esportazione non riuscita", str(exc), parent=self)
            return
        self.status_var.set(f"Esportato: {written.name}")


def run(store: DataStore | None = None, demo: DemoContext | None = None):
    """Start the Tk main loop."""
    MainApp(store, demo).mainloop()
