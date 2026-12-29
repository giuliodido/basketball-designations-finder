"""Schema constants and first-run defaults."""
from __future__ import annotations

import json

from ..gui.theme import APP_VERSION


APP_VERSION = "6.0.0"
SCHEMA_VERSION = 9

LIST_FILE_MAGIC = "GAP_MB_DESIGNAZIONI_LISTA"
LIST_FILE_VERSION = 1
LIST_FILE_EXTENSION = ".gapmblist"
VALID_KINDS = {"ARBITRO", "UDC"}


class ListImportError(ValueError):
    """Errore di validazione di un file lista condivisibile."""


# L'ordine qui definito è anche l'ordine di visualizzazione predefinito dei risultati.
# I campi fip_scope/fip_code servono soprattutto alla ricerca degli Ufficiali di Campo:
# FIP non offre una ricerca diretta per cognome UdC, quindi il programma interroga le pagine
# dei campionati pertinenti e poi cerca i nominativi nelle designazioni della data scelta.
DEFAULT_COMPETITIONS = [
    {"id": "a_nazionale_m", "name": "Serie A Nazionale Maschile", "enabled": True,
     "aliases": ["nazionale*serie a m", "serie a nazionale m", "serie a nazionale maschile", "serie a m"],
     "fip_scope": "NATIONAL_M", "fip_code": "A1/M"},
    {"id": "a2_nazionale_m", "name": "Serie A2 Nazionale Maschile", "enabled": True,
     "aliases": ["nazionale*serie a2 m", "serie a2 nazionale m", "serie a2 nazionale maschile", "serie a2 m"],
     "fip_scope": "NATIONAL_M", "fip_code": "A2/M"},
    {"id": "b_nazionale_m", "name": "Serie B Nazionale Maschile", "enabled": True,
     "aliases": ["nazionale*serie b m", "serie b nazionale m", "serie b nazionale maschile", "serie b m"],
     "fip_scope": "NATIONAL_M", "fip_code": "B/M"},
    {"id": "b_interregionale_m", "name": "Serie B Interregionale Maschile", "enabled": True,
     "aliases": ["serie b interregionale m", "serie b interregionale maschile", "b interregionale"],
     "fip_scope": "LOMBARDIA_M", "fip_code": ""},
    {"id": "serie_c_m", "name": "Serie C Maschile", "enabled": True,
     "aliases": ["serie c m", "serie c maschile"],
     "fip_scope": "LOMBARDIA_M", "fip_code": ""},
    {"id": "dr1_m", "name": "Divisione Regionale 1 Maschile", "enabled": True,
     "aliases": ["divisione regionale 1", "dr1", "dr 1"],
     "fip_scope": "LOMBARDIA_M", "fip_code": ""},
    {"id": "u19_ecc_m", "name": "U19 Eccellenza Maschile", "enabled": True,
     "aliases": ["under 19*eccellenza", "u19*eccellenza", "u 19*eccellenza"],
     "fip_scope": "NATIONAL_M", "fip_code": ""},
    {"id": "u17_ecc_m", "name": "U17 Eccellenza Maschile", "enabled": True,
     "aliases": ["under 17*eccellenza", "u17*eccellenza", "u 17*eccellenza"],
     "fip_scope": "LOMBARDIA_M", "fip_code": ""},
    {"id": "serie_a_f", "name": "Serie A Femminile", "enabled": True,
     "aliases": ["serie a1 f", "serie a femminile", "nazionale*serie a1 f", "serie a1 femminile"],
     "fip_scope": "NATIONAL_F", "fip_code": "A1/F"},
    {"id": "serie_a2_f", "name": "Serie A2 Femminile", "enabled": True,
     "aliases": ["serie a2 f", "serie a2 femminile", "nazionale*serie a2 f"],
     "fip_scope": "NATIONAL_F", "fip_code": "A2/F"},
    {"id": "serie_b_f", "name": "Serie B Femminile", "enabled": True,
     "aliases": ["serie b f", "serie b femminile"],
     "fip_scope": "LOMBARDIA_F", "fip_code": ""},
]

DEFAULT_REFEREE_GROUPS = [
    "SERIE A",
    "SERIE A2",
    "SERIE B NAZIONALE",
    "SERIE B INTERREGIONALE",
    "SERIE C",
    "DIVISIONE REGIONALE 1",
    "U19 ECCELLENZA",
    "U17 ECCELLENZA",
    "DA CLASSIFICARE",
]
DEFAULT_UDC_GROUPS = ["NAZIONALI", "REGIONALI", "DA CLASSIFICARE"]

# No people ship with the application: each installation enters or imports its own lists.
DEFAULT_PEOPLE: list[dict] = []


def default_data() -> dict:
    """Return a fresh configuration with no people."""
    return {
        "schema_version": SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "settings": {"timeout_seconds": 20, "request_delay_seconds": 0.5, "cache_ttl_seconds": 0, "catalog_auto_sync_hours": 168},
        "fip_catalog": {"schema_version": 3, "last_sync_utc": "", "source_count": 0, "competition_count": 0, "sources": []},
        "groups": {"ARBITRO": list(DEFAULT_REFEREE_GROUPS), "UDC": list(DEFAULT_UDC_GROUPS)},
        "competitions": json.loads(json.dumps(DEFAULT_COMPETITIONS)),
        "people": json.loads(json.dumps(DEFAULT_PEOPLE)),
    }
