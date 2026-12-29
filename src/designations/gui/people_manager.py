"""Referee and table official lists."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import ttk, messagebox, filedialog

from .person_dialog import PersonDialog
from .theme import UI_FONT
from .widgets import ScrollableFrame
from ..storage.defaults import LIST_FILE_EXTENSION, ListImportError
from ..storage.store import DataStore


class PeopleManager(tk.Toplevel):
    """Window that manages referees or table officials in groups."""
    def __init__(self, master, store: DataStore, data: dict, kind: str, on_saved):
        super().__init__(master)
        self.store = store; self.data = data; self.kind = kind; self.on_saved = on_saved
        self.title("Lista arbitri" if kind == "ARBITRO" else "Lista ufficiali di campo")
        self.geometry("980x720")
        self.minsize(820, 600)
        self.transient(master)

        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)
        header = ttk.Frame(root)
        header.pack(fill="x")
        ttk.Label(header, text=self.title(), font=(UI_FONT, 13, "bold")).pack(side="left")
        ttk.Button(header, text="+ Aggiungi gruppo", command=self.add_group).pack(side="right", padx=3)
        ttk.Button(header, text="+ Aggiungi persona", command=self.add_person).pack(side="right", padx=3)

        ttk.Label(root, text="Clicca sul nome del gruppo per aprirlo/chiuderlo. I gruppi determinano solo ordine e organizzazione, non limitano automaticamente i campionati. Puoi aggiungere persone di qualsiasi provincia italiana; Comune e Provincia FIP sono facoltativi e consigliati per distinguere eventuali omonimi.", wraplength=900).pack(fill="x", pady=(6,5))

        share = ttk.Frame(root)
        share.pack(fill="x", pady=(0,8))
        kind_label = "arbitri" if self.kind == "ARBITRO" else "ufficiali di campo"
        ttk.Label(share, text=f"Condivisione lista {kind_label}:", font=(UI_FONT, 9, "bold")).pack(side="left")
        ttk.Button(share, text="Esporta lista...", command=self.export_list).pack(side="left", padx=(8,3))
        ttk.Button(share, text="Importa lista...", command=self.import_list).pack(side="left", padx=3)
        ttk.Label(share, text="Il file trasferisce gruppi, persone, stato attivo e filtri campionati.", foreground="#667085").pack(side="left", padx=(10,0))
        self.scroll = ScrollableFrame(root)
        self.scroll.pack(fill="both", expand=True)
        self.open_state: dict[str, bool] = {}
        self.refresh()

    def refresh(self):
        """Rebuild the group list."""
        for child in self.scroll.inner.winfo_children(): child.destroy()
        groups = self.data["groups"][self.kind]
        comps = {c["id"]: c["name"] for c in self.data["competitions"]}
        for group in groups:
            outer = ttk.Frame(self.scroll.inner, relief="groove", borderwidth=1)
            outer.pack(fill="x", pady=4, padx=2)
            header = ttk.Frame(outer)
            header.pack(fill="x")
            persons = [p for p in self.data["people"] if p["kind"] == self.kind and p["group"] == group]
            is_open = self.open_state.get(group, True)
            body = ttk.Frame(outer)
            toggle = ttk.Button(header, text=("▼ " if is_open else "▶ ") + f"{group} ({len(persons)})", command=lambda g=group: self.toggle_group(g))
            toggle.pack(side="left", fill="x", expand=True)
            ttk.Button(header, text="Rinomina", command=lambda g=group: self.rename_group(g)).pack(side="right", padx=2)
            ttk.Button(header, text="Elimina gruppo", command=lambda g=group: self.delete_group(g)).pack(side="right", padx=2)
            ttk.Button(header, text="↓", width=3, command=lambda g=group: self.move_group(g, 1)).pack(side="right", padx=1)
            ttk.Button(header, text="↑", width=3, command=lambda g=group: self.move_group(g, -1)).pack(side="right", padx=1)
            ttk.Button(header, text="+ Persona", command=lambda g=group: self.add_person(g)).pack(side="right", padx=2)
            if not is_open:
                continue
            body.pack(fill="x", padx=6, pady=6)
            tree = ttk.Treeview(body, columns=("name","location","active","comps"), show="headings", height=max(2, min(8, len(persons))))
            tree.heading("name", text="Nome e cognome"); tree.heading("location", text="Comune / Prov."); tree.heading("active", text="Attivo"); tree.heading("comps", text="Territori monitorati" if self.kind == "UDC" else "Campionati visibili")
            tree.column("name", width=225); tree.column("location", width=155); tree.column("active", width=70, anchor="center"); tree.column("comps", width=440)
            tree.pack(fill="x", expand=True)
            for p in persons:
                if self.kind == "UDC" and p.get("territories"):
                    ct = ("TUTTE LE REGIONI + NAZIONALE" if "*" in p["territories"] else ", ".join(p["territories"]))
                elif p.get("all_competitions", True):
                    ct = "TUTTI I CAMPIONATI (LEGACY)"
                else:
                    names = [comps.get(cid, cid) for cid in p.get("competition_ids", [])]
                    ct = ", ".join(names) if names else "NESSUNO"
                location = " / ".join(x for x in [str(p.get("city", "")).upper(), str(p.get("province", "")).upper()] if x) or "—"
                tree.insert("", "end", iid=p["id"], values=(f"{p['first_name']} {p['last_name']}", location, "Sì" if p.get("active",True) else "No", ct))
            actions = ttk.Frame(body)
            actions.pack(fill="x", pady=(5,0))
            ttk.Button(actions, text="Modifica selezionato", command=lambda t=tree: self.edit_selected(t)).pack(side="left", padx=2)
            ttk.Button(actions, text="Preferita sì/no", command=lambda t=tree: self.toggle_active_selected(t)).pack(side="left", padx=2)
            ttk.Button(actions, text="Elimina selezionato", command=lambda t=tree: self.delete_selected(t)).pack(side="left", padx=2)
            tree.bind("<Double-1>", lambda e, t=tree: self.edit_selected(t))

    def toggle_group(self, group):
        """Expand or collapse a group."""
        self.open_state[group] = not self.open_state.get(group, True)
        self.refresh()

    def export_list(self):
        """Export the list to a shareable file."""
        label = "Arbitri" if self.kind == "ARBITRO" else "Ufficiali_di_Campo"
        today = datetime.now().strftime("%Y-%m-%d")
        path = filedialog.asksaveasfilename(
            parent=self,
            title=f"Esporta lista {label.replace('_', ' ')}",
            defaultextension=LIST_FILE_EXTENSION,
            filetypes=[("Lista designazioni", f"*{LIST_FILE_EXTENSION}")],
            initialfile=f"Lista_{label}_{today}{LIST_FILE_EXTENSION}",
        )
        if not path:
            return
        try:
            payload = self.store.export_people_list(self.data, self.kind, path)
            people_n = len(payload.get("people", []))
            groups_n = len(payload.get("groups", []))
            messagebox.showinfo(
                "Lista esportata",
                f"Esportazione completata.\n\nPersone: {people_n}\nGruppi: {groups_n}\n\n"
                "Puoi inviare questo file a un collega: potrà importarlo direttamente nello stesso software.",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Errore esportazione", f"Impossibile esportare la lista:\n{exc}", parent=self)

    def import_list(self):
        """Import a list file after validation and confirmation."""
        label = "Arbitri" if self.kind == "ARBITRO" else "Ufficiali di Campo"
        path = filedialog.askopenfilename(
            parent=self,
            title=f"Importa lista {label}",
            filetypes=[("Lista designazioni", f"*{LIST_FILE_EXTENSION}")],
        )
        if not path:
            return

        try:
            payload = self.store.read_people_list(path, self.kind)
            people_n = len(payload.get("people", []))
            groups_n = len(payload.get("groups", []))
            filtered_n = sum(1 for p in payload.get("people", []) if not p.get("all_competitions", True))
            created = payload.get("created_with", {}) if isinstance(payload.get("created_with"), dict) else {}
            origin_version = str(created.get("version", "non indicata"))

            ok = messagebox.askyesno(
                "Importa lista",
                f"File valido: Lista {label}\n\n"
                f"Persone: {people_n}\n"
                f"Gruppi: {groups_n}\n"
                f"Persone con filtri campionati personalizzati: {filtered_n}\n"
                f"Versione software di origine: {origin_version}\n\n"
                f"L'importazione SOSTITUIRÀ l'attuale lista {label.lower()} sul tuo PC, "
                "ma NON toccherà l'altra lista. Eventuali campionati necessari ai filtri verranno aggiunti in sicurezza.\n\n"
                "Continuare?",
                parent=self,
            )
            if not ok:
                return

            merged = self.store.apply_people_list(self.data, payload, self.kind)
            self.store.save(merged)
            self.data.clear()
            self.data.update(merged)
            self.open_state.clear()
            self.on_saved()
            self.refresh()
            messagebox.showinfo(
                "Importazione completata",
                f"Lista {label} importata correttamente.\n\n{people_n} persone e {groups_n} gruppi caricati.",
                parent=self,
            )
        except ListImportError as exc:
            messagebox.showerror(
                "File lista non valido",
                "Il file selezionato non può essere importato.\nNessun dato è stato modificato.\n\n" + str(exc),
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror(
                "Errore importazione",
                "Importazione annullata. Nessun dato è stato modificato.\n\n" + str(exc),
                parent=self,
            )


    def move_group(self, group, delta):
        """Move a group up or down."""
        arr = self.data["groups"][self.kind]
        if group not in arr:
            return
        i = arr.index(group)
        j = i + delta
        if j < 0 or j >= len(arr):
            return
        arr[i], arr[j] = arr[j], arr[i]
        self._commit()

    def add_group(self):
        """Create a group with a unique name."""
        name = self._ask_text("Nuovo gruppo", "Nome del gruppo / massimo campionato:")
        if not name: return
        if name in self.data["groups"][self.kind]:
            messagebox.showerror("Duplicato", "Esiste già un gruppo con questo nome.", parent=self); return
        self.data["groups"][self.kind].append(name)
        self.open_state[name] = True
        self._commit()

    def rename_group(self, old):
        """Rename a group and move its people."""
        name = self._ask_text("Rinomina gruppo", "Nuovo nome:", old)
        if not name or name == old: return
        if name in self.data["groups"][self.kind]:
            messagebox.showerror("Duplicato", "Esiste già un gruppo con questo nome.", parent=self); return
        arr = self.data["groups"][self.kind]
        arr[arr.index(old)] = name
        for p in self.data["people"]:
            if p["kind"] == self.kind and p["group"] == old: p["group"] = name
        self.open_state[name] = self.open_state.pop(old, True)
        self._commit()

    def delete_group(self, group):
        """Delete a group; at least one must remain."""
        groups = self.data["groups"][self.kind]
        if len(groups) <= 1:
            messagebox.showerror("Operazione non consentita", "Deve rimanere almeno un gruppo.", parent=self); return
        people = [p for p in self.data["people"] if p["kind"] == self.kind and p["group"] == group]
        if people:
            messagebox.showerror("Gruppo non vuoto", "Sposta o elimina prima le persone presenti nel gruppo.", parent=self); return
        if messagebox.askyesno("Conferma", f"Eliminare il gruppo '{group}'?", parent=self):
            groups.remove(group); self._commit()

    def add_person(self, group=None):
        """Open the dialog for a new person."""
        dlg = PersonDialog(self, self.kind, self.data["groups"][self.kind], self.data["competitions"], {"group": group} if group else None)
        self.wait_window(dlg)
        if dlg.result:
            self.data["people"].append(dlg.result); self._commit()

    def edit_selected(self, tree):
        """Edit the selected person."""
        sel = tree.selection()
        if not sel: return
        p = next((x for x in self.data["people"] if x["id"] == sel[0]), None)
        if not p: return
        dlg = PersonDialog(self, self.kind, self.data["groups"][self.kind], self.data["competitions"], p)
        self.wait_window(dlg)
        if dlg.result:
            p.clear(); p.update(dlg.result); self._commit()

    def toggle_active_selected(self, tree):
        """Enable or disable the selected person."""
        sel = tree.selection()
        if not sel: return
        p = next((x for x in self.data["people"] if x["id"] == sel[0]), None)
        if p:
            p["active"] = not p.get("active", True); self._commit()

    def delete_selected(self, tree):
        """Delete the selected person after confirmation."""
        sel = tree.selection()
        if not sel: return
        p = next((x for x in self.data["people"] if x["id"] == sel[0]), None)
        if not p: return
        if messagebox.askyesno("Conferma", f"Eliminare {p['first_name']} {p['last_name']}?", parent=self):
            self.data["people"] = [x for x in self.data["people"] if x["id"] != p["id"]]; self._commit()

    def _commit(self):
        self.store.save(self.data); self.on_saved(); self.refresh()

    def _ask_text(self, title, prompt, initial=""):
        win = tk.Toplevel(self); win.title(title); win.geometry("460x150"); win.transient(self); win.grab_set()
        frame = ttk.Frame(win, padding=12); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=prompt).pack(anchor="w")
        var = tk.StringVar(value=initial); ent = ttk.Entry(frame, textvariable=var); ent.pack(fill="x", pady=8); ent.focus_set(); ent.select_range(0,"end")
        result = {"v": None}
        def ok(): result["v"] = var.get().strip().upper(); win.destroy()
        b=ttk.Frame(frame); b.pack(anchor="e"); ttk.Button(b,text="Annulla",command=win.destroy).pack(side="left",padx=3); ttk.Button(b,text="OK",command=ok).pack(side="left",padx=3)
        self.wait_window(win); return result["v"]
