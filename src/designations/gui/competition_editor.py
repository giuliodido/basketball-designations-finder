"""Competition catalogue window."""
from __future__ import annotations

import json
import queue
import threading
import uuid
import tkinter as tk
from tkinter import ttk, messagebox

from .theme import IS_MACOS, UI_FONT_SEMIBOLD
from .widgets import _competition_hierarchy, _ensure_tree_path
from ..scraper.catalog import sync_fip_catalog
from ..storage.store import DataStore
from ..text import normalize_text


class CompetitionEditor(tk.Toplevel):
    """Window that lists and edits competitions and syncs the catalogue."""
    SCOPE_OPTIONS = [
        ("AUTO", "Automatico (compatibilità)"),
        ("NATIONAL_M", "Nazionale maschile (legacy)"),
        ("NATIONAL_F", "Nazionale femminile (legacy)"),
        ("LOMBARDIA_M", "Lombardia maschile (legacy)"),
        ("LOMBARDIA_F", "Lombardia femminile (legacy)"),
    ]

    def __init__(self, master, store: DataStore, data: dict, on_saved):
        super().__init__(master)
        self.store = store
        self.data = data
        self.on_saved = on_saved
        self.title("Catalogo / campionati FIP")
        self.geometry("1250x760")
        self.minsize(980, 600)
        self.transient(master)
        self.filter_var = tk.StringVar()
        self.sync_running = False

        top = ttk.Frame(self, padding=14)
        top.pack(fill="both", expand=True)
        top.columnconfigure(0, weight=1)
        top.rowconfigure(3, weight=1)

        ttk.Label(top, text="Catalogo FIP e categorie", font=(UI_FONT_SEMIBOLD, 14, "bold" if IS_MACOS else "normal")).grid(row=0, column=0, sticky="w")
        self.catalog_info = ttk.Label(top, text=self._catalog_summary(), foreground="#64748b")
        self.catalog_info.grid(row=1, column=0, sticky="w", pady=(2, 8))

        toolbar = ttk.Frame(top)
        toolbar.grid(row=0, column=1, rowspan=2, sticky="e")
        self.sync_btn = ttk.Button(toolbar, text="↻ Sincronizza catalogo FIP", command=self.sync_catalog)
        self.sync_btn.pack(side="left", padx=3)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=7)
        ttk.Button(toolbar, text="Preferita sì/no", command=self.toggle_enabled).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Aggiungi manuale", command=self.add).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Modifica", command=self.edit).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Elimina manuale", command=self.delete).pack(side="left", padx=3)

        filterbar = ttk.Frame(top)
        filterbar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 7))
        filterbar.columnconfigure(1, weight=1)
        ttk.Label(filterbar, text="Filtra catalogo:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ent = ttk.Entry(filterbar, textvariable=self.filter_var)
        ent.grid(row=0, column=1, sticky="ew")
        ent.bind("<KeyRelease>", lambda _e: self.refresh())
        ttk.Button(filterbar, text="Pulisci", command=lambda: (self.filter_var.set(""), self.refresh())).grid(row=0, column=2, padx=(6, 0))
        ttk.Button(filterbar, text="Preferisci visibili", command=lambda: self.set_visible_enabled(True)).grid(row=0, column=3, padx=(12, 3))
        ttk.Button(filterbar, text="Rimuovi preferenza", command=lambda: self.set_visible_enabled(False)).grid(row=0, column=4, padx=3)

        self.tree = ttk.Treeview(
            top, columns=("enabled", "name", "source", "code", "state"),
            show="tree headings", selectmode="browse",
        )
        self.tree.heading("#0", text="Sezione FIP")
        self.tree.column("#0", width=230, minwidth=160, anchor="w")
        for key, title, width in [
            ("enabled", "Preferita", 90),
            ("name", "Categoria FIP", 300),
            ("source", "Ambito", 260),
            ("code", "Codice FIP", 110),
            ("state", "Catalogo", 130),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=70, anchor="center" if key in {"enabled", "code", "state"} else "w")
        self.tree.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(0, 6))
        self.tree.bind("<Double-1>", lambda _e: self.toggle_enabled())
        sb = ttk.Scrollbar(top, orient="vertical", command=self.tree.yview, style="Modern.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        sb.grid(row=3, column=2, sticky="ns")

        note = (
            "'Sincronizza catalogo FIP' legge direttamente dal portale le sezioni nazionali maschili/femminili, tutte le regioni, "
            "eventuali comitati/delegazioni provinciali e TUTTE le categorie presenti nei menu (Serie, DR, giovanili, Coppe, Supercoppe, Kellogg's, ecc.). "
            "Le nuove categorie possono nascere non preferite, ma questo NON limita una persona impostata su 'Tutte': in quel caso il planner UdC considera tutte le categorie FIP disponibili. "
            "Il flag Preferita serve per organizzazione e selezioni rapide. Le categorie FIP non vengono eliminate se spariscono a fine evento: vengono marcate 'non vista nell'ultima sync'."
        )
        ttk.Label(top, text=note, wraplength=1160, foreground="#64748b", justify="left").grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.refresh()

    def _catalog_summary(self):
        meta = self.data.get("fip_catalog", {}) if isinstance(self.data.get("fip_catalog"), dict) else {}
        last = str(meta.get("last_sync_utc", "") or "")
        if not last:
            return "Catalogo dinamico non ancora sincronizzato. Premi 'Sincronizza catalogo FIP'."
        return f"Ultima sincronizzazione: {last[:19].replace('T', ' ')} UTC • sorgenti {meta.get('source_count', 0)} • categorie FIP {meta.get('competition_count', 0)}"

    def _visible_competitions(self):
        q = normalize_text(self.filter_var.get())
        comps = list(self.data.get("competitions", []))
        if q:
            comps = [c for c in comps if q in normalize_text(" | ".join([
                str(c.get("name", "")), str(c.get("source_label", "")), str(c.get("fip_code", "")),
                str(c.get("source_region", "")), str(c.get("source_committee", "")), " ".join(c.get("aliases", [])),
            ]))]
        comps.sort(key=lambda c: (
            tuple(normalize_text(x) for x in _competition_hierarchy(c)),
            normalize_text(str(c.get("name", ""))),
            0 if c.get("enabled", True) else 1,
        ))
        return comps

    def refresh(self):
        """Rebuild the competition table from the current filters."""
        for x in self.tree.get_children():
            self.tree.delete(x)
        groups: dict[tuple[str, ...], str] = {}
        for comp in self._visible_competitions():
            origin = "FIP" if comp.get("catalog_origin") == "FIP" else "Manuale/legacy"
            if comp.get("catalog_invalid_reason"):
                origin = "FIP • record legacy non valido"
            elif comp.get("catalog_origin") == "FIP" and not comp.get("catalog_available", True):
                origin = "FIP • non vista ora"
            source = str(comp.get("source_label", "")) or self._scope_label(str(comp.get("fip_scope", "AUTO")))
            parent = _ensure_tree_path(self.tree, groups, _competition_hierarchy(comp))
            self.tree.insert(
                parent, "end", iid=str(comp["id"]), text="",
                values=(
                    "Sì" if comp.get("enabled", True) else "No",
                    comp.get("name", ""), source,
                    comp.get("fip_code", "") or "Auto", origin,
                ),
            )
        self.catalog_info.configure(text=self._catalog_summary())

    @classmethod
    def _scope_label(cls, scope: str) -> str:
        return dict(cls.SCOPE_OPTIONS).get(scope, "Automatico")

    def sync_catalog(self):
        """Download the competition catalogue in a worker thread."""
        if self.sync_running:
            return
        self.sync_running = True
        self.sync_btn.configure(state="disabled", text="Sincronizzazione...")
        progress = tk.Toplevel(self)
        progress.title("Sincronizzazione catalogo FIP")
        progress.geometry("640x210")
        progress.transient(self)
        progress.grab_set()
        f = ttk.Frame(progress, padding=16)
        f.pack(fill="both", expand=True)
        status = tk.StringVar(value="Connessione al portale FIP...")
        ttk.Label(f, text="Sto leggendo direttamente il catalogo FIP nazionale e regionale.", font=(UI_FONT_SEMIBOLD, 11, "bold" if IS_MACOS else "normal")).pack(anchor="w")
        ttk.Label(f, textvariable=status, wraplength=600).pack(anchor="w", pady=(10, 8))
        bar = ttk.Progressbar(f, mode="determinate")
        bar.pack(fill="x", pady=6)
        ttk.Label(f, text="La prima sincronizzazione può richiedere alcuni minuti: include tutte le regioni e gli eventuali comitati territoriali.", foreground="#64748b", wraplength=600).pack(anchor="w", pady=(6, 0))
        q: queue.Queue[tuple] = queue.Queue()
        snapshot = json.loads(json.dumps(self.data))
        settings = dict(snapshot.get("settings", {}))

        def log_cb(level, msg):
            q.put(("log", level, msg))
        def prog_cb(done, total, msg):
            q.put(("progress", done, total, msg))
        def worker():
            try:
                updated, stats = sync_fip_catalog(
                    snapshot,
                    timeout_seconds=float(settings.get("timeout_seconds", 20)),
                    request_delay_seconds=float(settings.get("request_delay_seconds", 0.2)),
                    log=log_cb, progress=prog_cb,
                )
                q.put(("done", updated, stats))
            except Exception as exc:
                q.put(("error", f"{type(exc).__name__}: {exc}"))
        threading.Thread(target=worker, daemon=True).start()

        def pump():
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == "progress":
                        _, done, total, msg = item
                        bar["maximum"] = max(1, total)
                        bar["value"] = done
                        status.set(msg)
                    elif item[0] == "log":
                        _, level, msg = item
                        status.set(msg)
                        # Inoltra al log principale se disponibile.
                        try:
                            self.master.log.append(level, msg)
                        except Exception:
                            pass
                    elif item[0] == "done":
                        _, updated, stats = item
                        self.store.save(updated)
                        self.data.clear(); self.data.update(updated)
                        self.on_saved()
                        self.refresh()
                        self.sync_running = False
                        self.sync_btn.configure(state="normal", text="↻ Sincronizza catalogo FIP")
                        progress.destroy()
                        messagebox.showinfo(
                            "Catalogo FIP aggiornato",
                            f"Sincronizzazione completata.\n\nRegioni rilevate: {stats.regions}\nSorgenti FIP: {stats.sources}\nCategorie presenti: {stats.competitions}\nNuove categorie aggiunte: {stats.new_competitions}\nSorgenti non raggiunte: {stats.unavailable_sources}\n\nLe nuove categorie sono subito disponibili alle persone impostate su 'Tutte'; il flag Preferita serve solo per organizzazione/selezioni rapide.",
                            parent=self,
                        )
                        return
                    elif item[0] == "error":
                        self.sync_running = False
                        self.sync_btn.configure(state="normal", text="↻ Sincronizza catalogo FIP")
                        progress.destroy()
                        messagebox.showerror("Errore catalogo FIP", item[1], parent=self)
                        return
            except queue.Empty:
                pass
            if progress.winfo_exists():
                progress.after(120, pump)
        progress.after(120, pump)

    def toggle_enabled(self):
        """Toggle the preferred flag of the selected competition."""
        sel = self.tree.selection()
        if not sel:
            return
        cid = sel[0]
        comp = next((c for c in self.data["competitions"] if str(c.get("id")) == cid), None)
        if not comp:
            return
        comp["enabled"] = not comp.get("enabled", True)
        self.store.save(self.data); self.on_saved(); self.refresh()
        if self.tree.exists(cid):
            self.tree.selection_set(cid); self.tree.see(cid)

    def set_visible_enabled(self, value: bool):
        """Set the preferred flag of every visible competition."""
        visible = self._visible_competitions()
        if not visible:
            return
        label = "impostare come preferite" if value else "rimuovere la preferenza da"
        if len(visible) > 80 and not messagebox.askyesno("Conferma", f"Vuoi {label} {len(visible)} categorie visibili?\n\nQuesta preferenza non limita le persone impostate su Tutte; serve solo per organizzazione e selezioni rapide.", parent=self):
            return
        ids = {str(c.get("id")) for c in visible}
        for comp in self.data["competitions"]:
            if str(comp.get("id")) in ids:
                comp["enabled"] = value
        self.store.save(self.data); self.on_saved(); self.refresh()

    def _dialog(self, comp=None):
        comp = comp or {}
        dynamic = comp.get("catalog_origin") == "FIP"
        win = tk.Toplevel(self)
        win.title("Categoria FIP" if dynamic else "Campionato manuale")
        win.geometry("760x600")
        win.transient(self); win.grab_set()
        frame = ttk.Frame(win, padding=18); frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1); frame.rowconfigure(6, weight=1)
        name_var = tk.StringVar(value=comp.get("name", ""))
        enabled_var = tk.BooleanVar(value=comp.get("enabled", True))
        scope_label_to_code = {label: code for code, label in self.SCOPE_OPTIONS}
        code_to_scope_label = {code: label for code, label in self.SCOPE_OPTIONS}
        scope_var = tk.StringVar(value=code_to_scope_label.get(str(comp.get("fip_scope", "AUTO")), "Automatico (compatibilità)"))
        code_var = tk.StringVar(value=comp.get("fip_code", ""))
        ttk.Label(frame, text="Nome visualizzato:").grid(row=0,column=0,sticky="w",pady=6,padx=(0,12))
        ttk.Entry(frame,textvariable=name_var).grid(row=0,column=1,sticky="ew",pady=6)
        ttk.Checkbutton(frame,text="Categoria preferita nel catalogo",variable=enabled_var).grid(row=1,column=1,sticky="w",pady=4)
        if dynamic:
            ttk.Label(frame,text="Sorgente FIP:").grid(row=2,column=0,sticky="w",pady=6,padx=(0,12))
            ttk.Label(frame,text=str(comp.get("source_label", ""))).grid(row=2,column=1,sticky="w",pady=6)
            ttk.Label(frame,text="Codice FIP:").grid(row=3,column=0,sticky="w",pady=6,padx=(0,12))
            ttk.Label(frame,text=code_var.get() or "—").grid(row=3,column=1,sticky="w",pady=6)
            ttk.Label(frame,text="Questi metadati provengono dal catalogo FIP e vengono aggiornati automaticamente.",foreground="#64748b").grid(row=4,column=1,sticky="w")
        else:
            ttk.Label(frame,text="Sorgente ricerca UdC:").grid(row=2,column=0,sticky="w",pady=6,padx=(0,12))
            ttk.Combobox(frame,textvariable=scope_var,state="readonly",values=[x[1] for x in self.SCOPE_OPTIONS]).grid(row=2,column=1,sticky="ew",pady=6)
            ttk.Label(frame,text="Codice campionato FIP:").grid(row=3,column=0,sticky="w",pady=6,padx=(0,12))
            ttk.Entry(frame,textvariable=code_var).grid(row=3,column=1,sticky="ew",pady=6)
            ttk.Label(frame,text="Per copertura completa è preferibile usare 'Sincronizza catalogo FIP' invece di inserire categorie a mano.",foreground="#64748b").grid(row=4,column=1,sticky="w")
        ttk.Label(frame,text="Alias FIP (uno per riga):").grid(row=6,column=0,sticky="nw",pady=6,padx=(0,12))
        txt=tk.Text(frame,height=14,wrap="word",relief="solid",borderwidth=1); txt.grid(row=6,column=1,sticky="nsew",pady=6)
        txt.insert("1.0","\n".join(comp.get("aliases",[])))
        result={}
        def save():
            name=name_var.get().strip()
            if not name:
                messagebox.showerror("Dato mancante","Inserisci il nome.",parent=win); return
            result.update({"name":name,"enabled":enabled_var.get(),"aliases":[x.strip() for x in txt.get("1.0","end").splitlines() if x.strip()]})
            if not dynamic:
                result["fip_scope"]=scope_label_to_code.get(scope_var.get(),"AUTO")
                result["fip_code"]=code_var.get().strip()
            win.destroy()
        b=ttk.Frame(frame); b.grid(row=7,column=0,columnspan=2,sticky="e",pady=(12,0))
        ttk.Button(b,text="Annulla",command=win.destroy).pack(side="left",padx=4); ttk.Button(b,text="Salva",command=save).pack(side="left",padx=4)
        self.wait_window(win); return result or None

    def add(self):
        """Create a manual competition."""
        res=self._dialog()
        if not res: return
        res.update({"id":"comp_"+uuid.uuid4().hex[:10],"catalog_origin":"","fip_params":{},"source_label":""})
        self.data["competitions"].append(res); self.store.save(self.data); self.on_saved(); self.refresh()

    def edit(self):
        """Edit the selected competition."""
        sel=self.tree.selection()
        if not sel:return
        comp=next((c for c in self.data["competitions"] if str(c.get("id"))==sel[0]),None)
        if not comp:return
        res=self._dialog(comp)
        if not res:return
        comp.update(res); self.store.save(self.data); self.on_saved(); self.refresh()
        if self.tree.exists(str(comp["id"])): self.tree.selection_set(str(comp["id"]))

    def delete(self):
        """Delete the selected competition after confirmation."""
        sel=self.tree.selection()
        if not sel:return
        cid=sel[0]; comp=next((c for c in self.data["competitions"] if str(c.get("id"))==cid),None)
        if not comp:return
        if comp.get("catalog_origin")=="FIP":
            messagebox.showinfo("Categoria FIP","Le categorie sincronizzate non vengono eliminate: disattivala. Questo permette di riconoscerla se FIP la ripubblica in futuro.",parent=self); return
        if not messagebox.askyesno("Conferma",f"Eliminare '{comp.get('name')}'?",parent=self):return
        self.data["competitions"]=[c for c in self.data["competitions"] if str(c.get("id"))!=cid]
        for person in self.data["people"]:
            person["competition_ids"]=[x for x in person.get("competition_ids",[]) if x!=cid]
        self.store.save(self.data); self.on_saved(); self.refresh()
