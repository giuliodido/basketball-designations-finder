"""About box and quick manual."""
from __future__ import annotations

import platform
import sys
import tkinter as tk
from tkinter import ttk, messagebox

from .theme import APP_VERSION, AUTHOR_NAME, IS_MACOS, UI_FONT


class HelpWindows:
    """Mixin providing the about and manual windows."""
    def open_about(self):
        """Show the about window."""
        win = tk.Toplevel(self)
        win.title("Informazioni - Regional Basketball Designations Finder")
        win.geometry("610x470")
        win.resizable(False, False)
        win.transient(self)
        win.grab_set()

        header = ttk.Frame(win, style="Header.TFrame", padding=(22, 18))
        header.pack(fill="x")
        ttk.Label(header, text="REGIONAL BASKETBALL DESIGNATIONS FINDER", style="HeaderTitle.TLabel").pack(anchor="w")
        ttk.Label(header, text=f"Designazioni FIP • versione {APP_VERSION}", style="HeaderSub.TLabel").pack(anchor="w", pady=(2, 0))

        card = ttk.Frame(win, style="Card.TFrame", padding=(24, 22))
        card.pack(fill="both", expand=True, padx=18, pady=18)
        ttk.Label(card, text="Informazioni sul software", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            card,
            text=(
                "Applicazione per la ricerca delle designazioni pubbliche di arbitri e Ufficiali di Campo, "
                "con filtri per categoria, territorio e nominativo ed esportazione CSV/JSON."
            ),
            style="Muted.TLabel", wraplength=530, justify="left",
        ).pack(anchor="w", pady=(7, 18))

        ttk.Separator(card, orient="horizontal").pack(fill="x", pady=(0, 18))
        ttk.Label(card, text="IDEAZIONE E SVILUPPO", style="Muted.TLabel").pack(anchor="w")
        ttk.Label(card, text=AUTHOR_NAME, style="Title.TLabel").pack(anchor="w", pady=(3, 1))
        ttk.Label(
            card, text=f"Software ideato e realizzato da {AUTHOR_NAME}. Progetto non affiliato alla FIP.",
            style="Muted.TLabel", wraplength=530, justify="left",
        ).pack(anchor="w", pady=(0, 8))
        system_name = "macOS" if IS_MACOS else ("Windows" if sys.platform.startswith("win") else platform.system())
        ttk.Label(
            card, text=f"Sistema rilevato: {system_name} • {platform.machine() or 'architettura non rilevata'}",
            style="Muted.TLabel", wraplength=530, justify="left",
        ).pack(anchor="w", pady=(0, 18))
        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.pack(fill="x", side="bottom")
        ttk.Button(buttons, text="Chiudi", style="Accent.TButton", command=win.destroy).pack(side="right")
        win.bind("<Escape>", lambda _e: win.destroy())

    def open_manual(self):
        """Show the user manual."""
        win = tk.Toplevel(self)
        win.title("Manuale - Regional Basketball Designations Finder")
        win.geometry("820x690")
        win.minsize(690, 560)
        win.transient(self)

        header = ttk.Frame(win, style="Header.TFrame", padding=(20, 15))
        header.pack(fill="x")
        ttk.Label(header, text="MANUALE RAPIDO", style="HeaderTitle.TLabel").pack(anchor="w")
        ttk.Label(header, text="Come configurare e usare il programma", style="HeaderSub.TLabel").pack(anchor="w")

        body = ttk.Frame(win, style="Card.TFrame", padding=18)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        txt = tk.Text(
            body, wrap="word", relief="flat", bg="#ffffff", fg="#243746",
            font=(UI_FONT, 10), padx=10, pady=8, spacing1=2, spacing3=5,
        )
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview, style="Modern.Vertical.TScrollbar")
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        manual = (
            f"REGIONAL BASKETBALL DESIGNATIONS FINDER - Manuale v{APP_VERSION}\n\n"
            "1. DATA O INTERVALLO\n"
            "Usa i campi Dal e Al nel formato GG-MM-AAAA. Per un solo giorno inserisci la stessa data; "
            "per più giorni imposta un intervallo inclusivo, anche attraversando mesi diversi (es. 29-09-2026 → 05-10-2026).\n\n"
            "2. CERCA ARBITRI\n"
            "Premi 'CERCA ARBITRI'. Il programma prova prima il filtro FIP DAL/AL + cognome e usa fallback automatici; "
            "poi mantiene solo le gare realmente comprese nel periodo e nei campionati consentiti per la persona.\n\n"
            "3. CATALOGO FIP DINAMICO\n"
            "Apri 'Campionati' e premi 'Sincronizza catalogo FIP'. Il software legge direttamente le sezioni Nazionali M/F, "
            "tutte le regioni presenti nel portale, eventuali comitati/province e ogni categoria mostrata nei menu FIP: Serie, Divisioni, "
            "Eccellenza, Gold, Regionali, Coppe, Supercoppe, Kellogg's e categorie pubblicate in futuro. Il flag catalogo serve per organizzazione/preferenze; "
            "quando una persona è impostata su 'Tutti', la ricerca UdC considera comunque tutte le categorie FIP disponibili per non perdere designazioni.\n\n"
            "4. CERCA UFFICIALI DI CAMPO\n"
            "Premi 'CERCA UFFICIALI DI CAMPO'. FIP non offre un filtro per cognome UdC: il software scansiona le categorie selezionate, "
            "scopre automaticamente tutte le Fasi e tutti i Gironi disponibili e controlla Segnapunti, Cronometrista, 24 secondi, "
            "Addetto Referto Elettronico e Statistici. Se il filtro DAL/AL non restituisce gare, segue le giornate fino al periodo richiesto.\n\n"
            "5. PERSONE DI QUALSIASI PROVINCIA / OMONIMI\n"
            "In Lista arbitri / Lista ufficiali di campo puoi aggiungere persone di tutta Italia. Nome, cognome e gruppo sono obbligatori; Comune e Provincia FIP sono facoltativi e consigliati per distinguere omonimi. "
            "Comune e Provincia FIP sono facoltativi; è consigliato inserirli per distinguere eventuali omonimi. "
            "È possibile usare anche l'iniziale del nome quando la provincia è indicata.\n\n"
            "6. FILTRI PER PERSONA E GRUPPI\n"
            "I gruppi servono a organizzare e ordinare le persone. Per ogni persona puoi monitorare tutti i campionati oppure solo "
            "quelli selezionati.\n\n"
            "7. IMPORTA / ESPORTA LISTE\n"
            "Le due liste hanno 'Esporta lista' e 'Importa lista'. Il file .gapmblist trasferisce gruppi, persone, stato attivo, "
            "filtri campionato e Comune/Provincia. File casuali, corrotti o del tipo sbagliato vengono rifiutati senza modificare i dati.\n\n"
            "8. RISULTATI\n"
            "Le designazioni sono divise per campionato e ordinate per data e ora. Ogni riga mostra data, persona, ruolo, partita, "
            "indirizzo completo e orario. Seleziona una riga per i dettagli.\n\n"
            "9. FILTRO LOCALE\n"
            "'Filtra questi risultati' compare solo dopo una ricerca: non interroga FIP, ma filtra ciò che è già stato trovato per "
            "nome, cognome, squadra, ruolo, data, palazzetto, via, città, provincia o orario.\n\n"
            "10. COPIA / CSV\n"
            "Puoi copiare la selezione, copiare tutti i risultati visibili nel formato Instagram oppure esportare in CSV o JSON. Negli "
            "intervalli il testo include anche la data della gara.\n\n"
            "11. DIAGNOSTICA\n"
            "Il log resta nascosto. Apri 'Diagnostica' solo se qualcosa non torna: mostra richieste FIP, fallback giornate, gare lette e match.\n\n"
            f"Ideazione e sviluppo: {AUTHOR_NAME}\n"
        )
        txt.insert("1.0", manual)
        txt.configure(state="disabled")
