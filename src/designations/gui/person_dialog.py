"""Person edit dialog."""
from __future__ import annotations

import uuid
import tkinter as tk
from tkinter import ttk, messagebox

from ..filters.competitions import competition_territory, territory_key
from .theme import UI_FONT
from .widgets import _competition_hierarchy, _ensure_tree_path
from ..text import normalize_text


class PersonDialog(tk.Toplevel):
    """Modal form for one referee or table official."""
    def __init__(self, master, kind: str, groups: list[str], competitions: list[dict], person: dict | None = None):
        super().__init__(master)
        self.result = None
        self.kind = kind
        self.groups = groups
        self.competitions = competitions
        self.person = person or {}
        self.title("Arbitro" if kind == "ARBITRO" else "Ufficiale di campo")
        self.geometry("900x780")
        self.minsize(760, 650)
        self.transient(master); self.grab_set()

        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(12, weight=1)

        self.first_var = tk.StringVar(value=self.person.get("first_name", ""))
        self.last_var = tk.StringVar(value=self.person.get("last_name", ""))
        self.city_var = tk.StringVar(value=self.person.get("city", ""))
        self.province_var = tk.StringVar(value=self.person.get("province", ""))
        self.group_var = tk.StringVar(value=self.person.get("group", groups[0] if groups else "DA CLASSIFICARE"))
        self.active_var = tk.BooleanVar(value=self.person.get("active", True))
        self.all_var = tk.BooleanVar(value=self.person.get("all_competitions", True))
        self.comp_filter_var = tk.StringVar()
        self.selected_comp_ids = set(str(x) for x in self.person.get("competition_ids", []))

        ttk.Label(frame,text="Nome / iniziale:").grid(row=0,column=0,sticky="w",pady=5)
        ttk.Entry(frame,textvariable=self.first_var).grid(row=0,column=1,sticky="ew",pady=5)
        ttk.Label(frame,text="Cognome:").grid(row=1,column=0,sticky="w",pady=5)
        ttk.Entry(frame,textvariable=self.last_var).grid(row=1,column=1,sticky="ew",pady=5)
        ttk.Label(frame,text="Comune FIP (facoltativo):").grid(row=2,column=0,sticky="w",pady=5)
        ttk.Entry(frame,textvariable=self.city_var).grid(row=2,column=1,sticky="ew",pady=5)
        ttk.Label(frame,text="Provincia FIP (facoltativa):").grid(row=3,column=0,sticky="w",pady=5)
        ttk.Entry(frame,textvariable=self.province_var,width=8).grid(row=3,column=1,sticky="w",pady=5)
        ttk.Label(
            frame,
            text="Comune e provincia non sono obbligatori. È consigliato inserirli quando esistono omonimi o quando usi soltanto l'iniziale del nome: se compilati, il programma li usa per rendere il riconoscimento più preciso.",
            foreground="#64748b", wraplength=650, justify="left",
        ).grid(row=4,column=1,sticky="w",pady=(0,5))
        ttk.Label(frame,text="Gruppo / massimo campionato:").grid(row=5,column=0,sticky="w",pady=5)
        ttk.Combobox(frame,textvariable=self.group_var,values=groups,state="readonly").grid(row=5,column=1,sticky="ew",pady=5)
        ttk.Checkbutton(frame,text="Attivo",variable=self.active_var).grid(row=6,column=1,sticky="w",pady=5)

        ttk.Separator(frame).grid(row=7,column=0,columnspan=2,sticky="ew",pady=10)
        if kind == "UDC":
            self._build_udc_territories(frame)
            return
        ttk.Label(frame,text="Quali categorie vuoi monitorare per questa persona?",font=(UI_FONT,10,"bold")).grid(row=8,column=0,columnspan=2,sticky="w")
        all_label = (
            "Tutti i campionati (per gli arbitri mostra anche nuove categorie FIP non ancora sincronizzate)"
            if kind == "ARBITRO" else
            "Tutte le categorie FIP disponibili (incluse quelle aggiunte in futuro)"
        )
        ttk.Checkbutton(frame,text=all_label,variable=self.all_var,command=self._toggle_custom_state).grid(row=9,column=0,columnspan=2,sticky="w",pady=5)

        searchbar=ttk.Frame(frame); searchbar.grid(row=10,column=0,columnspan=2,sticky="ew",pady=(4,5)); searchbar.columnconfigure(1,weight=1)
        ttk.Label(searchbar,text="Filtra categorie:").grid(row=0,column=0,sticky="w",padx=(0,8))
        ent=ttk.Entry(searchbar,textvariable=self.comp_filter_var); ent.grid(row=0,column=1,sticky="ew")
        ent.bind("<KeyRelease>",lambda _e:self._refresh_comp_tree())
        ttk.Button(searchbar,text="Pulisci",command=lambda:(self.comp_filter_var.set(""),self._refresh_comp_tree())).grid(row=0,column=2,padx=(6,0))

        ttk.Label(frame,text="Clic/doppio clic su una categoria per selezionarla. Il filtro della persona ha sempre precedenza sullo stato del catalogo: 'Tutte' cerca ogni categoria FIP disponibile; una selezione personalizzata cerca esattamente le categorie scelte.",foreground="#64748b",wraplength=790).grid(row=11,column=0,columnspan=2,sticky="w",pady=(0,5))

        self.comp_tree=ttk.Treeview(frame,columns=("sel","source","state"),show="tree headings",selectmode="browse")
        self.comp_tree.heading("#0",text="Categoria FIP"); self.comp_tree.column("#0",width=330)
        self.comp_tree.heading("sel",text="Selezionata"); self.comp_tree.column("sel",width=90,anchor="center")
        self.comp_tree.heading("source",text="Sorgente"); self.comp_tree.column("source",width=340)
        self.comp_tree.heading("state",text="Preferita"); self.comp_tree.column("state",width=90,anchor="center")
        self.comp_tree.grid(row=12,column=0,columnspan=2,sticky="nsew")
        sb=ttk.Scrollbar(frame,orient="vertical",command=self.comp_tree.yview,style="Modern.Vertical.TScrollbar"); self.comp_tree.configure(yscrollcommand=sb.set); sb.grid(row=12,column=2,sticky="ns")
        self.comp_tree.bind("<Button-1>",self._tree_click)
        self.comp_tree.bind("<Double-1>",self._tree_double)

        tools=ttk.Frame(frame); tools.grid(row=13,column=0,columnspan=2,sticky="w",pady=6)
        ttk.Button(tools,text="Seleziona visibili",command=lambda:self._select_visible(True)).pack(side="left",padx=(0,4))
        ttk.Button(tools,text="Deseleziona visibili",command=lambda:self._select_visible(False)).pack(side="left",padx=4)

        buttons=ttk.Frame(frame); buttons.grid(row=14,column=0,columnspan=2,sticky="e",pady=(8,0))
        ttk.Button(buttons,text="Annulla",command=self.destroy).pack(side="left",padx=4)
        ttk.Button(buttons,text="Salva",command=self.save).pack(side="left",padx=4)
        self._refresh_comp_tree(); self._toggle_custom_state()

    def _build_udc_territories(self, frame):
        """Il filtro UdC sceglie territori, non categorie/ID di stagione.

        Le vecchie liste non sono alterate alla lettura: proponiamo un mapping
        dei territori esistenti e lo salviamo soltanto quando l'utente conferma.
        """
        region_names = [
            "Abruzzo", "Basilicata", "Calabria", "Campania", "Emilia-Romagna",
            "Friuli-Venezia Giulia", "Lazio", "Liguria", "Lombardia", "Marche",
            "Molise", "Piemonte", "Puglia", "Sardegna", "Sicilia", "Toscana",
            "Trentino-Alto Adige", "Umbria", "Valle d'Aosta", "Veneto",
        ]
        # Accogli anche i nomi territoriali effettivi del catalogo corrente FIP,
        # comprese eventuali delegazioni con denominazioni particolari.
        from_catalog = {
            competition_territory(c).title() for c in self.competitions
            if str(c.get("catalog_origin", "")) == "FIP"
            and competition_territory(c) not in {"", "NAZIONALE"}
        }
        # Il portale usa 'Emilia Romagna' e 'Friuli Venezia Giulia' senza trattino:
        # non creare due checkbox per lo stesso territorio amministrativo.
        display_by_key = {territory_key(x): x for x in region_names}
        for name in sorted(from_catalog, key=normalize_text):
            display_by_key.setdefault(territory_key(name), name)
        region_names = sorted(display_by_key.values(), key=normalize_text)
        self.territory_names = ["Nazionale"] + region_names
        old = self.person.get("territories")
        if isinstance(old, list) and old:
            selected = {territory_key(x) for x in old}
        elif self.person and self.person.get("all_competitions", False):
            selected = {"*"}  # Vecchio 'Tutte': lo preserviamo senza perderne l'ambito.
        elif self.person:
            selected = {
                territory_key(competition_territory(c))
                for c in self.competitions
                if str(c.get("id")) in set(self.person.get("competition_ids", []))
                and competition_territory(c)
            }
            if not selected:
                selected = {"lombardia", "nazionale"}
        else:
            selected = {"lombardia", "nazionale"}

        ttk.Label(
            frame,
            text="Seleziona i territori FIP da monitorare (tutti i campionati, maschili e femminili)",
            font=(UI_FONT, 10, "bold"), wraplength=760,
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(4,7))
        ttk.Label(
            frame,
            text="Esempio: Lombardia + Nazionale = tutti i campionati FIP lombardi e tutti quelli nazionali, "
                 "comprese U19 Gold e U19 Eccellenza. Non serve spuntare singoli campionati.",
            wraplength=740, foreground="#64748b", justify="left",
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(0,7))

        outer=ttk.LabelFrame(frame,text="Regioni e Nazionale",padding=(12,10))
        outer.grid(row=10,column=0,columnspan=2,sticky="nsew",pady=4)
        for i in range(3): outer.columnconfigure(i,weight=1)
        self.all_territories_var = tk.BooleanVar(value="*" in selected)
        self.territory_vars = {}
        for i, name in enumerate(self.territory_names):
            var = tk.BooleanVar(value=territory_key(name) in selected and "*" not in selected)
            self.territory_vars[name] = var
            ttk.Checkbutton(
                outer, text=("Nazionale (tutti i nazionali)" if name == "Nazionale" else name),
                variable=var, command=self._update_udc_territory_checks,
            ).grid(row=i//3,column=i%3,sticky="w",padx=6,pady=5)
        ttk.Checkbutton(
            frame,text="Tutti i territori italiani (ricerca molto più lunga)",
            variable=self.all_territories_var,command=self._update_udc_territory_checks,
        ).grid(row=11,column=0,columnspan=2,sticky="w",pady=6)
        ttk.Label(
            frame,text="Se un campionato non compare nel catalogo o il sito FIP non è raggiungibile, "
                       "il programma segnala VERIFICA INCOMPLETA, non un falso 'nessuna designazione'.",
            wraplength=750,foreground="#64748b",
        ).grid(row=12,column=0,columnspan=2,sticky="w",pady=(5,8))
        buttons=ttk.Frame(frame)
        buttons.grid(row=13,column=0,columnspan=2,sticky="e",pady=(8,0))
        ttk.Button(buttons,text="Annulla",command=self.destroy).pack(side="left",padx=5)
        ttk.Button(buttons,text="Salva UDC",command=self.save).pack(side="left",padx=5)
        self._update_udc_territory_checks()

    def _update_udc_territory_checks(self):
        # Quando l'opzione tutte è selezionata, le singole spunte non sono ambigue.
        if self.all_territories_var.get():
            for v in self.territory_vars.values():
                v.set(False)

    def _filtered_competitions(self):
        q=normalize_text(self.comp_filter_var.get())
        comps=list(self.competitions)
        if q:
            comps=[c for c in comps if q in normalize_text(" | ".join([str(c.get("name","")),str(c.get("source_label","")),str(c.get("source_region","")),str(c.get("source_committee","")),str(c.get("fip_code",""))]))]
        comps.sort(key=lambda c:(tuple(normalize_text(x) for x in _competition_hierarchy(c)),normalize_text(str(c.get("name","")))))
        return comps

    def _refresh_comp_tree(self):
        for x in self.comp_tree.get_children(): self.comp_tree.delete(x)
        parents: dict[tuple[str, ...], str] = {}
        for comp in self._filtered_competitions():
            source=str(comp.get("source_label","") or "Categorie manuali / compatibilità")
            parent=_ensure_tree_path(self.comp_tree, parents, _competition_hierarchy(comp))
            cid=str(comp.get("id"))
            state = "Sì" if comp.get("enabled",True) else "No"
            if comp.get("catalog_origin") == "FIP" and not comp.get("catalog_available", True):
                state = "Non disponibile"
            self.comp_tree.insert(parent,"end",iid=cid,text=str(comp.get("name","")),values=("✓" if cid in self.selected_comp_ids else "",source,state))

    def _toggle_id(self,cid):
        if cid not in {str(c.get("id")) for c in self.competitions}: return
        if cid in self.selected_comp_ids:self.selected_comp_ids.remove(cid)
        else:self.selected_comp_ids.add(cid)
        if self.comp_tree.exists(cid): self.comp_tree.set(cid,"sel","✓" if cid in self.selected_comp_ids else "")

    def _tree_click(self,event):
        if self.all_var.get(): return
        row=self.comp_tree.identify_row(event.y)
        if row and row in {str(c.get("id")) for c in self.competitions}:
            # Un click sulla colonna 'Selezionata' è sufficiente; il doppio clic funziona ovunque.
            col=self.comp_tree.identify_column(event.x)
            if col=="#1": self._toggle_id(row)
    def _tree_double(self,event):
        if self.all_var.get(): return
        row=self.comp_tree.identify_row(event.y)
        if row and row in {str(c.get("id")) for c in self.competitions}: self._toggle_id(row)
    def _select_visible(self,value):
        if self.all_var.get(): return
        ids={str(c.get("id")) for c in self._filtered_competitions()}
        if value:self.selected_comp_ids.update(ids)
        else:self.selected_comp_ids.difference_update(ids)
        self._refresh_comp_tree()
    def _toggle_custom_state(self):
        state="disabled" if self.all_var.get() else "normal"
        try:self.comp_tree.configure(selectmode="none" if self.all_var.get() else "browse")
        except tk.TclError:pass

    def save(self):
        """Validate the form and set the result."""
        first=self.first_var.get().strip(); last=self.last_var.get().strip(); city=self.city_var.get().strip(); province=self.province_var.get().strip().upper(); group=self.group_var.get().strip()
        if not first or not last or not group:
            messagebox.showerror("Dato mancante","Nome, cognome e gruppo sono obbligatori.",parent=self); return
        if province and (len(province)!=2 or not province.isalpha()):
            messagebox.showerror("Provincia non valida","Se compili la provincia, inserisci una sigla FIP di 2 lettere (es. MB, MI, RM, TO). Puoi anche lasciarla vuota.",parent=self); return
        if self.kind == "UDC":
            territories = (["*"] if self.all_territories_var.get() else [
                name.upper() for name, var in self.territory_vars.items() if var.get()
            ])
            if not territories:
                messagebox.showerror("Territori mancanti", "Seleziona almeno una regione o Nazionale.", parent=self)
                return
            self.result = {
                "id":self.person.get("id","person_"+uuid.uuid4().hex[:12]),"kind":self.kind,"group":group,
                "first_name":first,"last_name":last,"city":city,"province":province,"active":self.active_var.get(),
                "all_competitions":False,"competition_ids":[],"territories":territories,
            }
            self.destroy()
            return
        selected=sorted(self.selected_comp_ids)
        if not self.all_var.get() and not selected:
            if not messagebox.askyesno("Nessuna categoria","Non hai selezionato categorie: questa persona non produrrà risultati. Salvare comunque?",parent=self):return
        self.result={
            "id":self.person.get("id","person_"+uuid.uuid4().hex[:12]),"kind":self.kind,"group":group,
            "first_name":first,"last_name":last,"city":city,"province":province,"active":self.active_var.get(),
            "all_competitions":self.all_var.get(),"competition_ids":selected,
        }
        self.destroy()
