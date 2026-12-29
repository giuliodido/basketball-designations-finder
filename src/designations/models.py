"""Domain records and role constants."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


MAX_FIELD_LENGTH = 300
PERSON_KINDS = ("ARBITRO", "UDC")

REFEREE_ROLES = ["1° Arbitro", "2° Arbitro", "3° Arbitro"]
TABLE_ROLES = [
    "Segnapunti", "Cronometrista", "24 secondi",
    "Addetto Referto Elettronico", "Statistico 1", "Statistico 2",
]
ALL_ROLES = REFEREE_ROLES + TABLE_ROLES

ROLE_ALIASES = {
    "1° Arbitro": ["1° arbitro", "1º arbitro", "primo arbitro"],
    "2° Arbitro": ["2° arbitro", "2º arbitro", "secondo arbitro"],
    "3° Arbitro": ["3° arbitro", "3º arbitro", "terzo arbitro"],
    "Segnapunti": ["segnapunti", "segnapunti ufficiale"],
    "Cronometrista": ["cronometrista"],
    "24 secondi": ["24 secondi", "24 sec", "24''", '24"', "operatore 24 secondi", "addetto 24 secondi", "24 secondi/cronometrista", "addetto ai 24 secondi"],
    "Addetto Referto Elettronico": [
        "addetto referto elettronico", "referto elettronico", "addetto al referto elettronico",
        "addetto referto", "aref", "a.r.e.f.",
    ],
    "Statistico 1": ["statistico 1", "statistico1", "statistica 1", "statistica1", "1° statistico"],
    "Statistico 2": ["statistico 2", "statistico2", "statistica 2", "statistica2", "2° statistico"],
    # Separa correttamente le sezioni: l'Osservatore NON e' un UDC ricercato.
    "Osservatore": ["osservatore", "osservatore arbitri"],
}


def _clean(value: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:MAX_FIELD_LENGTH]


@dataclass(frozen=True)
class Person:
    """Referee or table official to search for."""
    id: str
    kind: str  # ARBITRO | UDC
    group: str
    first_name: str
    last_name: str
    active: bool
    all_competitions: bool
    competition_ids: tuple[str, ...]
    city: str = ""
    province: str = ""
    # UDC: territori indipendenti dai codici campionato stagionali.
    # Tupla vuota = compatibilita legacy con la selezione dei singoli campionati.
    territories: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in PERSON_KINDS:
            raise ValueError(f"Tipo persona non valido: {self.kind!r}")
        if not str(self.last_name).strip():
            raise ValueError("Cognome obbligatorio")

    @property
    def display_name(self) -> str:
        """First name then surname."""
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def fip_order_name(self) -> str:
        """Surname then first name, as printed by FIP."""
        return f"{self.last_name} {self.first_name}".strip()

    @property
    def allowed_roles(self) -> list[str]:
        """Roles that count for this kind of person."""
        return REFEREE_ROLES if self.kind == "ARBITRO" else TABLE_ROLES


@dataclass
class Game:
    """One game parsed from a results page."""
    date_text: str
    time_text: str
    home: str
    away: str
    championship_raw: str
    field: str
    city: str
    province: str
    officials: dict[str, str]
    block_text: str = ""

    def __post_init__(self) -> None:
        # Scraped text is untrusted: drop control characters and bound the length.
        for name in ("date_text", "time_text", "home", "away", "championship_raw", "field", "city", "province"):
            setattr(self, name, _clean(getattr(self, name)))
        self.officials = {role: _clean(value) for role, value in self.officials.items()}
        if not self.home or not self.away:
            raise ValueError("Gara priva di squadra di casa o ospite")


@dataclass
class Assignment:
    """A person's role in a game."""
    person: Person
    role: str
    game: Game
    competition_id: str
    competition_name: str


@dataclass
class FetchAttempt:
    """Diagnostic record of one download."""
    strategy: str
    url: str
    status_code: int | None
    bytes_count: int
    parsed_games: int
    target_date_games: int
    error: str = ""


@dataclass
class SearchResult:
    """Assignments plus the people and sources that could not be verified."""
    assignments: list[Assignment]
    missing_people: list[Person]
    warnings: list[str]
    attempts: list[FetchAttempt]
    # Persone per cui la ricerca non può essere dichiarata completa (timeout,
    # risposta FIP incoerente, sorgente non verificabile, ecc.). Non vanno mai
    # mostrate come semplicemente "senza designazione".
    incomplete_people: list[Person] = field(default_factory=list)
    coverage_warnings: list[str] = field(default_factory=list)
