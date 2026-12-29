"""Settings window."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from ..storage.store import DataStore


class SettingsWindow(tk.Toplevel):
    """Window for network settings and configuration files."""
    def __init__(self, master, store: DataStore, data: dict, on_saved):
        super().__init__(master)
        self.store=store; self.data=data; self.on_saved=on_saved
        self.title("Impostazioni")
        self.geometry("620x365")
        self.transient(master); self.grab_set()
        f=ttk.Frame(self,padding=14); f.pack(fill="both",expand=True); f.columnconfigure(1,weight=1)
        self.timeout=tk.StringVar(value=str(data["settings"].get("timeout_seconds",20)))
        self.delay=tk.StringVar(value=str(data["settings"].get("request_delay_seconds",0.2)))
        self.catalog_hours=tk.StringVar(value=str(data["settings"].get("catalog_auto_sync_hours",168)))
        ttk.Label(f,text="Timeout richieste FIP (secondi):").grid(row=0,column=0,sticky="w",pady=6); ttk.Entry(f,textvariable=self.timeout).grid(row=0,column=1,sticky="ew")
        ttk.Label(f,text="Pausa richieste FIP (secondi):").grid(row=1,column=0,sticky="w",pady=6); ttk.Entry(f,textvariable=self.delay).grid(row=1,column=1,sticky="ew")
        ttk.Label(f,text="Auto-sync catalogo dopo (ore):").grid(row=2,column=0,sticky="w",pady=6); ttk.Entry(f,textvariable=self.catalog_hours).grid(row=2,column=1,sticky="ew")
        ttk.Label(f,text="0 = disattivato. L'auto-sync parte solo dopo che hai eseguito almeno una sincronizzazione manuale del catalogo FIP.",foreground="#64748b",wraplength=390).grid(row=3,column=1,sticky="w")
        ttk.Separator(f).grid(row=4,column=0,columnspan=2,sticky="ew",pady=12)
        ttk.Button(f,text="Esporta configurazione...",command=self.export_cfg).grid(row=5,column=0,sticky="ew",pady=4)
        ttk.Button(f,text="Importa configurazione...",command=self.import_cfg).grid(row=5,column=1,sticky="ew",pady=4,padx=(6,0))
        ttk.Button(f,text="Ripristina dati iniziali",command=self.reset).grid(row=6,column=0,columnspan=2,sticky="ew",pady=4)
        ttk.Label(f,text="Tutte le modifiche a persone, gruppi e campionati vengono salvate automaticamente. Non serve modificare file manualmente.",wraplength=560).grid(row=7,column=0,columnspan=2,sticky="w",pady=10)
        b=ttk.Frame(f); b.grid(row=8,column=0,columnspan=2,sticky="e"); ttk.Button(b,text="Chiudi",command=self.destroy).pack(side="right",padx=3); ttk.Button(b,text="Salva",command=self.save_settings).pack(side="right",padx=3)

    def save_settings(self):
        """Validate and persist the settings."""
        try:
            t=float(self.timeout.get()); d=float(self.delay.get()); h=float(self.catalog_hours.get())
            if t<3 or t>120 or d<0 or d>10 or h<0 or h>8760: raise ValueError
        except ValueError:
            messagebox.showerror("Valore non valido","Timeout 3-120 secondi; pausa 0-10 secondi; auto-sync 0-8760 ore.",parent=self); return
        self.data["settings"]["timeout_seconds"]=t; self.data["settings"]["request_delay_seconds"]=d; self.data["settings"]["catalog_auto_sync_hours"]=h
        self.store.save(self.data); self.on_saved(); self.destroy()

    def export_cfg(self):
        """Export the configuration to a file."""
        path=filedialog.asksaveasfilename(parent=self,defaultextension=".json",filetypes=[("Configurazione designazioni","*.json")],initialfile="configurazione_designazioni.json")
        if path:
            self.store.export_to(path); messagebox.showinfo("Esportazione","Configurazione esportata.",parent=self)
    def import_cfg(self):
        """Replace the configuration with an imported file."""
        path=filedialog.askopenfilename(parent=self,filetypes=[("Configurazione designazioni","*.json"),("Tutti i file","*.*")])
        if not path:return
        try:
            new=self.store.import_from(path); self.data.clear(); self.data.update(new); self.on_saved(); messagebox.showinfo("Importazione","Configurazione importata.",parent=self); self.destroy()
        except Exception as e: messagebox.showerror("Errore",f"Configurazione non valida:\n{e}",parent=self)
    def reset(self):
        """Restore the default data after confirmation."""
        if messagebox.askyesno("Ripristino","Ripristinare i dati iniziali? Verranno perse le modifiche non esportate.",parent=self):
            new=self.store.reset(); self.data.clear(); self.data.update(new); self.on_saved(); self.destroy()
