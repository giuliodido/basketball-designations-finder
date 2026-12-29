"""Local JSON persistence and shareable people lists."""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..gui.theme import APP_VERSION
from ..models import Person
from .defaults import DEFAULT_COMPETITIONS, DEFAULT_REFEREE_GROUPS, DEFAULT_UDC_GROUPS, LIST_FILE_EXTENSION, LIST_FILE_MAGIC, LIST_FILE_VERSION, ListImportError, SCHEMA_VERSION, VALID_KINDS, default_data


def get_app_data_root(*, platform_name: str | None = None, home: Path | None = None, env: dict | None = None) -> Path:
    """Restituisce la cartella dati nativa del sistema operativo.

    Windows: %APPDATA%/GAP_MB_Designazioni (compatibile con le versioni precedenti)
    macOS:   ~/Library/Application Support/GAP_MB_Designazioni
    Linux:   $XDG_DATA_HOME/GAP_MB_Designazioni oppure ~/.local/share/GAP_MB_Designazioni
    """
    platform_name = platform_name or sys.platform
    home = Path(home) if home is not None else Path.home()
    env = os.environ if env is None else env

    if platform_name.startswith("win"):
        return Path(env.get("APPDATA", str(home))) / "GAP_MB_Designazioni"
    if platform_name == "darwin":
        return home / "Library" / "Application Support" / "GAP_MB_Designazioni"

    xdg = env.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else home / ".local" / "share"
    return base / "GAP_MB_Designazioni"


class DataStore:
    """JSON persistence of settings, competitions and people."""
    def __init__(self, root: Path | None = None) -> None:
        root = Path(root) if root is not None else get_app_data_root()
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.path = root / "dati.json"
        self.log_path = root / "designations.log"
        if not self.path.exists():
            self.save(default_data())

    def load(self) -> dict:
        """Load and migrate the data file, falling back to defaults."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            data = self._normalize(data)
            # Salva eventuali migrazioni in modo trasparente.
            self.save(data)
            return data
        except Exception:
            backup = self.path.with_suffix(".corrotto.json")
            try:
                shutil.copy2(self.path, backup)
            except Exception:
                pass
            data = default_data()
            self.save(data)
            return data

    def save(self, data: dict) -> None:
        """Normalise and write the data atomically."""
        data = self._normalize(data)
        fd, tmp_name = tempfile.mkstemp(prefix="designations_", suffix=".json", dir=str(self.root))
        os.close(fd)
        tmp = Path(tmp_name)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def reset(self) -> dict:
        """Replace the data with the defaults."""
        data = default_data()
        self.save(data)
        return data

    def export_to(self, destination: str) -> None:
        """Copy the data file to destination."""
        shutil.copy2(self.path, destination)

    def import_from(self, source: str) -> dict:
        """Load, normalise and save a configuration file."""
        data = json.loads(Path(source).read_text(encoding="utf-8"))
        data = self._normalize(data)
        self.save(data)
        return data


    def export_people_list(self, data: dict, kind: str, destination: str) -> dict:
        """Esporta una sola lista (Arbitri oppure UdC) in un formato portabile e validabile."""
        kind = str(kind).upper().strip()
        if kind not in VALID_KINDS:
            raise ValueError("Tipo lista non valido.")

        payload = self.build_people_list_payload(data, kind)
        dest = Path(destination)
        if dest.suffix.lower() != LIST_FILE_EXTENSION:
            dest = dest.with_suffix(LIST_FILE_EXTENSION)

        fd, tmp_name = tempfile.mkstemp(prefix="designations_list_", suffix=LIST_FILE_EXTENSION, dir=str(dest.parent))
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(dest)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass
        return payload

    def build_people_list_payload(self, data: dict, kind: str) -> dict:
        """Build a shareable list of one kind. Raises ValueError."""
        kind = str(kind).upper().strip()
        if kind not in VALID_KINDS:
            raise ValueError("Tipo lista non valido.")

        normalized = self._normalize(copy.deepcopy(data))
        groups = list(normalized.get("groups", {}).get(kind, []))
        people = [copy.deepcopy(p) for p in normalized.get("people", []) if p.get("kind") == kind]

        # Esportiamo soltanto le definizioni dei campionati effettivamente necessarie
        # ai filtri personalizzati della lista. Chi usa "tutti" continuerà ad usare
        # i campionati attivi sul proprio PC.
        referenced_ids: set[str] = set()
        for person in people:
            if not person.get("all_competitions", True):
                referenced_ids.update(str(x) for x in person.get("competition_ids", []))
        competitions = [
            copy.deepcopy(c) for c in normalized.get("competitions", [])
            if str(c.get("id")) in referenced_ids
        ]

        return {
            "magic": LIST_FILE_MAGIC,
            "format_version": LIST_FILE_VERSION,
            "list_kind": kind,
            "exported_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "created_with": {
                "application": "Regional Basketball Designations Finder",
                "version": APP_VERSION,
            },
            "groups": groups,
            "people": people,
            "competitions": competitions,
        }

    def read_people_list(self, source: str, expected_kind: str) -> dict:
        """Legge e valida completamente il file senza modificare alcun dato locale."""
        expected_kind = str(expected_kind).upper().strip()
        if expected_kind not in VALID_KINDS:
            raise ListImportError("Tipo lista richiesto non valido.")

        path = Path(source)
        try:
            if not path.is_file():
                raise ListImportError("Il file selezionato non esiste.")
            if path.stat().st_size > 5 * 1024 * 1024:
                raise ListImportError("Il file è troppo grande per essere una lista designazioni valida.")
            raw = path.read_text(encoding="utf-8-sig")
            payload = json.loads(raw)
        except ListImportError:
            raise
        except UnicodeDecodeError as exc:
            raise ListImportError("Il file non è un file lista designazioni leggibile.") from exc
        except json.JSONDecodeError as exc:
            raise ListImportError("Il file non contiene un formato lista designazioni valido.") from exc
        except OSError as exc:
            raise ListImportError(f"Impossibile leggere il file: {exc}") from exc

        return self._validate_people_list_payload(payload, expected_kind)

    def _validate_people_list_payload(self, payload: dict, expected_kind: str) -> dict:
        if not isinstance(payload, dict):
            raise ListImportError("Struttura del file non valida.")
        if payload.get("magic") != LIST_FILE_MAGIC:
            raise ListImportError("Il file non è stato creato dalla funzione 'Esporta lista' di Regional Basketball Designations Finder.")
        if payload.get("format_version") != LIST_FILE_VERSION:
            raise ListImportError("Versione del formato lista non supportata.")

        kind = str(payload.get("list_kind", "")).upper().strip()
        if kind not in VALID_KINDS:
            raise ListImportError("Il file non dichiara un tipo lista valido.")
        if kind != expected_kind:
            expected_label = "Arbitri" if expected_kind == "ARBITRO" else "Ufficiali di Campo"
            got_label = "Arbitri" if kind == "ARBITRO" else "Ufficiali di Campo"
            raise ListImportError(f"Questo file contiene una lista {got_label} e non può essere importato nella lista {expected_label}.")

        groups = payload.get("groups")
        people = payload.get("people")
        competitions = payload.get("competitions", [])
        if not isinstance(groups, list) or not groups:
            raise ListImportError("La lista non contiene gruppi validi.")
        if len(groups) > 200:
            raise ListImportError("La lista contiene troppi gruppi.")
        clean_groups: list[str] = []
        seen_groups: set[str] = set()
        for group in groups:
            if not isinstance(group, str):
                raise ListImportError("Nome gruppo non valido.")
            name = group.strip()
            if not name or len(name) > 120:
                raise ListImportError("Nome gruppo vuoto o troppo lungo.")
            key = name.casefold()
            if key in seen_groups:
                raise ListImportError(f"Gruppo duplicato nel file: {name}")
            seen_groups.add(key)
            clean_groups.append(name)

        if not isinstance(people, list) or len(people) > 5000:
            raise ListImportError("Elenco persone non valido o troppo grande.")
        if not isinstance(competitions, list) or len(competitions) > 5000:
            raise ListImportError("Elenco campionati incorporato non valido.")

        clean_competitions: list[dict] = []
        comp_ids: set[str] = set()
        for comp in competitions:
            if not isinstance(comp, dict):
                raise ListImportError("Definizione campionato non valida.")
            cid = str(comp.get("id", "")).strip()
            name = str(comp.get("name", "")).strip()
            if not cid or len(cid) > 120 or not name or len(name) > 180:
                raise ListImportError("Campionato incorporato con ID o nome non valido.")
            if cid in comp_ids:
                raise ListImportError(f"Campionato duplicato nel file: {name}")
            aliases = comp.get("aliases", [])
            if not isinstance(aliases, list) or len(aliases) > 100 or any(not isinstance(x, str) or len(x) > 250 for x in aliases):
                raise ListImportError(f"Alias non validi per il campionato: {name}")
            scope = str(comp.get("fip_scope", "AUTO"))
            if scope not in {"AUTO", "NATIONAL_M", "NATIONAL_F", "LOMBARDIA_M", "LOMBARDIA_F", "DYNAMIC"}:
                raise ListImportError(f"Sorgente FIP non valida per il campionato: {name}")
            fip_params = comp.get("fip_params", {})
            if not isinstance(fip_params, dict) or len(fip_params) > 30:
                raise ListImportError(f"Parametri FIP non validi per il campionato: {name}")
            clean_params = {}
            for k, v in fip_params.items():
                if not isinstance(k, str) or not isinstance(v, (str, int, float)) or len(k) > 80 or len(str(v)) > 250:
                    raise ListImportError(f"Parametri FIP non validi per il campionato: {name}")
                clean_params[k] = str(v)

            raw_sources = comp.get("fip_sources", [])
            if not isinstance(raw_sources, list) or len(raw_sources) > 250:
                raise ListImportError(f"Sorgenti FIP non valide per il campionato: {name}")
            clean_sources: list[dict] = []
            for src in raw_sources:
                if not isinstance(src, dict):
                    raise ListImportError(f"Sorgente FIP non valida per il campionato: {name}")
                src_params = src.get("params", {})
                if not isinstance(src_params, dict) or len(src_params) > 30:
                    raise ListImportError(f"Parametri sorgente FIP non validi per il campionato: {name}")
                csp = {}
                for k, v in src_params.items():
                    if not isinstance(k, str) or not isinstance(v, (str, int, float)) or len(k) > 80 or len(str(v)) > 250:
                        raise ListImportError(f"Parametri sorgente FIP non validi per il campionato: {name}")
                    csp[k] = str(v)
                clean_sources.append({
                    "source_id": str(src.get("source_id", ""))[:160],
                    "source_label": str(src.get("source_label", ""))[:250],
                    "region": str(src.get("region", ""))[:120],
                    "region_code": str(src.get("region_code", ""))[:30],
                    "committee": str(src.get("committee", ""))[:120],
                    "gender": str(src.get("gender", ""))[:8],
                    "params": csp,
                })
            comp_ids.add(cid)
            clean_competitions.append({
                "id": cid,
                "name": name,
                "enabled": bool(comp.get("enabled", True)),
                "aliases": [x.strip() for x in aliases if x.strip()],
                "fip_scope": scope,
                "fip_code": str(comp.get("fip_code", "")).strip()[:120],
                "fip_field": str(comp.get("fip_field", "codice_campionato")).strip()[:120] or "codice_campionato",
                "fip_params": clean_params,
                "fip_sources": clean_sources,
                "source_id": str(comp.get("source_id", ""))[:160],
                "source_label": str(comp.get("source_label", ""))[:250],
                "source_region": str(comp.get("source_region", ""))[:120],
                "source_region_code": str(comp.get("source_region_code", ""))[:30],
                "source_committee": str(comp.get("source_committee", ""))[:120],
                "source_gender": str(comp.get("source_gender", ""))[:8],
                "catalog_origin": str(comp.get("catalog_origin", ""))[:40],
                "catalog_key": str(comp.get("catalog_key", ""))[:300],
                "catalog_available": bool(comp.get("catalog_available", True)),
                "catalog_invalid_reason": str(comp.get("catalog_invalid_reason", ""))[:300],
            })

        clean_people: list[dict] = []
        person_ids: set[str] = set()
        group_lookup = {g.casefold(): g for g in clean_groups}
        for person in people:
            if not isinstance(person, dict):
                raise ListImportError("Voce persona non valida.")
            pid = str(person.get("id", "")).strip()
            first = str(person.get("first_name", "")).strip()
            last = str(person.get("last_name", "")).strip()
            p_kind = str(person.get("kind", "")).upper().strip()
            group_raw = str(person.get("group", "")).strip()
            group = group_lookup.get(group_raw.casefold())
            if not pid or len(pid) > 160 or pid in person_ids:
                raise ListImportError("ID persona mancante o duplicato nel file.")
            if p_kind != expected_kind:
                raise ListImportError(f"{first} {last}: tipo persona non compatibile con questa lista.")
            if not first or not last or len(first) > 100 or len(last) > 120:
                raise ListImportError("Nome o cognome persona non valido.")
            if group is None:
                raise ListImportError(f"{first} {last}: gruppo '{group_raw}' non presente nell'elenco gruppi.")
            active = person.get("active", True)
            all_comp = person.get("all_competitions", True)
            if not isinstance(active, bool) or not isinstance(all_comp, bool):
                raise ListImportError(f"{first} {last}: valori Attivo/Tutti i campionati non validi.")
            selected = person.get("competition_ids", [])
            if not isinstance(selected, list) or any(not isinstance(x, str) for x in selected):
                raise ListImportError(f"{first} {last}: filtro campionati non valido.")
            selected = list(dict.fromkeys(x.strip() for x in selected if x.strip()))
            territories = person.get("territories", [])
            if not isinstance(territories, list) or any(not isinstance(t, str) or len(t) > 80 for t in territories):
                raise ListImportError(f"{first} {last}: territori UDC non validi.")
            territories = list(dict.fromkeys(t.strip().upper() for t in territories if t.strip()))
            if not all_comp and not (p_kind == "UDC" and territories):
                missing_defs = [cid for cid in selected if cid not in comp_ids]
                if missing_defs:
                    raise ListImportError(
                        f"{first} {last}: il file non contiene la definizione di uno o più campionati selezionati."
                    )
            city = str(person.get("city", "")).strip()[:120]
            province = str(person.get("province", "")).strip().upper()[:2]
            if province and (len(province) != 2 or not province.isalpha()):
                raise ListImportError(f"{first} {last}: provincia FIP non valida (usa una sigla di 2 lettere, es. MB).")
            person_ids.add(pid)
            clean_people.append({
                "id": pid,
                "kind": expected_kind,
                "group": group,
                "first_name": first,
                "last_name": last,
                "city": city,
                "province": province,
                "active": active,
                "all_competitions": all_comp,
                "competition_ids": selected,
                "territories": territories if expected_kind == "UDC" else [],
            })

        clean = copy.deepcopy(payload)
        clean["list_kind"] = expected_kind
        clean["groups"] = clean_groups
        clean["people"] = clean_people
        clean["competitions"] = clean_competitions
        return clean

    def apply_people_list(self, current_data: dict, payload: dict, expected_kind: str) -> dict:
        """Restituisce una nuova configurazione con la lista importata; non salva finché il chiamante non decide."""
        expected_kind = str(expected_kind).upper().strip()
        payload = self._validate_people_list_payload(copy.deepcopy(payload), expected_kind)
        result = self._normalize(copy.deepcopy(current_data))

        existing_comp_by_id = {str(c.get("id")): c for c in result.get("competitions", [])}
        for comp in payload.get("competitions", []):
            cid = str(comp["id"])
            existing = existing_comp_by_id.get(cid)
            if existing is None:
                result["competitions"].append(copy.deepcopy(comp))
                existing_comp_by_id[cid] = result["competitions"][-1]
            else:
                # Le categorie sincronizzate FIP hanno ID stabile basato su sorgente+codice:
                # se FIP rinomina l'etichetta (sponsor, Kellogg's, ecc.) non è un conflitto.
                both_fip = existing.get("catalog_origin") == "FIP" and comp.get("catalog_origin") == "FIP"
                same_catalog = bool(existing.get("catalog_key")) and existing.get("catalog_key") == comp.get("catalog_key")
                if both_fip and same_catalog:
                    existing.update(copy.deepcopy(comp))
                elif str(existing.get("name", "")).strip().casefold() != str(comp.get("name", "")).strip().casefold():
                    raise ListImportError(
                        f"Conflitto sul campionato '{cid}': sul PC esiste come '{existing.get('name')}', "
                        f"mentre il file lo definisce come '{comp.get('name')}'. Nessun dato è stato modificato."
                    )

        result["groups"][expected_kind] = list(payload["groups"])
        other_people = [p for p in result.get("people", []) if p.get("kind") != expected_kind]
        used_other_ids = {str(p.get("id")) for p in other_people}
        imported_people = []
        for person in payload["people"]:
            p = copy.deepcopy(person)
            if str(p.get("id")) in used_other_ids:
                p["id"] = ("ref_" if expected_kind == "ARBITRO" else "udc_") + uuid.uuid4().hex[:16]
            imported_people.append(p)
        result["people"] = other_people + imported_people
        return self._normalize(result)

    @staticmethod
    def _default_comp_by_id() -> dict[str, dict]:
        return {str(c["id"]): c for c in DEFAULT_COMPETITIONS}

    def _normalize(self, data: dict) -> dict:
        if not isinstance(data, dict):
            data = default_data()

        old_schema = int(data.get("schema_version", 1) or 1)
        data["schema_version"] = SCHEMA_VERSION
        data["app_version"] = APP_VERSION
        data.setdefault("settings", {})
        data["settings"].setdefault("timeout_seconds", 20)
        data["settings"].setdefault("request_delay_seconds", 0.5)
        data["settings"].setdefault("catalog_auto_sync_hours", 168)
        data.setdefault("fip_catalog", {"schema_version": 3, "last_sync_utc": "", "source_count": 0, "competition_count": 0, "sources": []})
        if not isinstance(data.get("fip_catalog"), dict):
            data["fip_catalog"] = {"schema_version": 3, "last_sync_utc": "", "source_count": 0, "competition_count": 0, "sources": []}
        try:
            catalog_schema = int(data["fip_catalog"].get("schema_version", 1) or 1)
        except Exception:
            catalog_schema = 1
        had_previous_catalog = bool(str(data["fip_catalog"].get("last_sync_utc", "") or "").strip())
        data["fip_catalog"]["schema_version"] = 3
        data["fip_catalog"].setdefault("last_sync_utc", "")
        # Il planner UdC richiede il catalogo canonico con tutte le
        # sorgenti territoriali. Qualsiasi catalogo di schema precedente viene marcato
        # scaduto: alla prima ricerca UdC il software lo sincronizza PRIMA di cercare.
        if catalog_schema < 3 and had_previous_catalog:
            data["fip_catalog"]["last_sync_utc"] = "2000-01-01T00:00:00+00:00"
        data["fip_catalog"].setdefault("source_count", 0)
        data["fip_catalog"].setdefault("competition_count", 0)
        data["fip_catalog"].setdefault("sources", [])
        data.setdefault("groups", {})
        data["groups"].setdefault("ARBITRO", list(DEFAULT_REFEREE_GROUPS))
        data["groups"].setdefault("UDC", list(DEFAULT_UDC_GROUPS))
        data.setdefault("competitions", json.loads(json.dumps(DEFAULT_COMPETITIONS)))
        data.setdefault("people", [])

        # Migrazione: aggiunge metadati FIP alle competizioni esistenti senza
        # sovrascrivere nome, alias, attivazione o filtri scelti dall'utente.
        defaults = self._default_comp_by_id()
        for comp in data["competitions"]:
            comp.setdefault("id", "comp_" + uuid.uuid4().hex[:10])
            comp.setdefault("name", "Nuovo campionato")
            comp.setdefault("enabled", True)
            comp.setdefault("aliases", [])
            d = defaults.get(str(comp.get("id")), {})
            comp.setdefault("fip_scope", d.get("fip_scope", "AUTO"))
            comp.setdefault("fip_code", d.get("fip_code", ""))
            if comp.get("fip_scope") not in {"AUTO", "NATIONAL_M", "NATIONAL_F", "LOMBARDIA_M", "LOMBARDIA_F", "DYNAMIC"}:
                comp["fip_scope"] = "AUTO"
            comp["fip_code"] = str(comp.get("fip_code", "")).strip()
            comp.setdefault("fip_field", "codice_campionato")
            comp.setdefault("fip_params", {})
            if not isinstance(comp.get("fip_params"), dict):
                comp["fip_params"] = {}
            comp["fip_params"] = {str(k): str(v) for k, v in comp.get("fip_params", {}).items()}
            comp.setdefault("fip_sources", [])
            if not isinstance(comp.get("fip_sources"), list):
                comp["fip_sources"] = []
            clean_sources = []
            seen_source_params = set()
            for src in comp.get("fip_sources", []):
                if not isinstance(src, dict):
                    continue
                params = src.get("params", {})
                if not isinstance(params, dict):
                    continue
                params = {str(k): str(v) for k, v in params.items()}
                key = tuple(sorted(params.items()))
                if key in seen_source_params:
                    continue
                seen_source_params.add(key)
                clean_sources.append({
                    "source_id": str(src.get("source_id", "")),
                    "source_label": str(src.get("source_label", "")),
                    "region": str(src.get("region", "")),
                    "region_code": str(src.get("region_code", "")),
                    "committee": str(src.get("committee", "")),
                    "gender": str(src.get("gender", "")).upper(),
                    "params": params,
                })
            comp["fip_sources"] = clean_sources
            comp.setdefault("source_id", "")
            comp.setdefault("source_label", "")
            comp.setdefault("source_region", "")
            comp.setdefault("source_region_code", "")
            comp.setdefault("source_committee", "")
            comp.setdefault("source_gender", "")
            comp.setdefault("catalog_origin", "")
            comp.setdefault("catalog_key", "")
            comp.setdefault("catalog_available", True)
            comp.setdefault("catalog_invalid_reason", "")

        # Alla prima migrazione v4, riordina soltanto i campionati standard in modo
        # naturale (Serie A -> A2 -> B -> ...), lasciando eventuali personalizzati in fondo.
        if old_schema < 4:
            wanted = [c["id"] for c in DEFAULT_COMPETITIONS]
            rank = {cid: i for i, cid in enumerate(wanted)}
            data["competitions"].sort(key=lambda c: (rank.get(str(c.get("id")), 10_000), str(c.get("name", ""))))

        comp_ids = {str(c.get("id")) for c in data["competitions"]}

        normalized_people = []
        for p in data["people"]:
            if not isinstance(p, dict):
                continue
            p.setdefault("id", "person_" + uuid.uuid4().hex[:12])
            kind = p.get("kind", "ARBITRO")
            if kind not in {"ARBITRO", "UDC"}:
                kind = "ARBITRO"
            p["kind"] = kind
            if not data["groups"][kind]:
                data["groups"][kind].append("DA CLASSIFICARE")
            if p.get("group") not in data["groups"][kind]:
                p["group"] = data["groups"][kind][-1]
            p.setdefault("first_name", "")
            p.setdefault("last_name", "")
            p.setdefault("city", "")
            p.setdefault("province", "")
            p["city"] = str(p.get("city", "")).strip()[:120]
            province = str(p.get("province", "")).strip().upper()[:2]
            p["province"] = province if (not province or (len(province) == 2 and province.isalpha())) else ""
            p.setdefault("active", True)
            p.setdefault("all_competitions", True)
            selected = [str(x) for x in p.get("competition_ids", []) if str(x) in comp_ids]
            p["competition_ids"] = selected
            if kind == "UDC":
                territories = p.get("territories", [])
                if not isinstance(territories, list):
                    territories = []
                p["territories"] = list(dict.fromkeys(
                    str(x).strip().upper() for x in territories
                    if isinstance(x, str) and str(x).strip() and len(str(x)) <= 80
                ))
            if p["first_name"] and p["last_name"]:
                normalized_people.append(p)
        data["people"] = normalized_people
        return data

    @staticmethod
    def people_as_objects(data: dict) -> list[Person]:
        """Convert stored records to Person instances."""
        out: list[Person] = []
        for p in data.get("people", []):
            out.append(Person(
                id=str(p["id"]), kind=str(p["kind"]), group=str(p["group"]),
                first_name=str(p["first_name"]), last_name=str(p["last_name"]),
                active=bool(p.get("active", True)), all_competitions=bool(p.get("all_competitions", True)),
                competition_ids=tuple(str(x) for x in p.get("competition_ids", [])),
                city=str(p.get("city", "")), province=str(p.get("province", "")),
                territories=tuple(str(t) for t in p.get("territories", []) if str(t).strip()),
            ))
        return out
