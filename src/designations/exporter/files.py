"""CSV and JSON export with file name sanitisation and formula injection protection."""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from pathlib import Path

from ..models import Assignment

CSV_COLUMNS = ["tipo", "gruppo", "nome", "cognome", "ruolo", "campionato", "casa", "ospite",
               "data", "ora", "citta", "campo_indirizzo_completo"]
_ALLOWED_SUFFIXES = {".csv", ".json"}
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
# Spreadsheet applications evaluate cells starting with these characters (CWE-1236).
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def sanitize_filename(name: str, default: str = "export", max_length: int = 120) -> str:
    """Reduce an untrusted string to a single safe path component."""
    value = unicodedata.normalize("NFKC", str(name or ""))
    value = re.split(r"[\\/]+", value)[-1]
    value = re.sub(r'[<>:"|?*\x00-\x1f]+', "_", value).strip(" .")
    if not value:
        return default
    stem, suffix = Path(value).stem, Path(value).suffix
    if stem.split(".")[0].upper() in _RESERVED:
        stem = f"_{stem}"
    return stem[: max_length - len(suffix)] + suffix


def resolve_output_path(directory: str | Path, name: str) -> Path:
    """Resolve a file name inside directory. Raises ValueError on traversal or suffix."""
    base = Path(directory).resolve()
    target = (base / sanitize_filename(name)).resolve()
    if target.parent != base:
        raise ValueError("Il percorso di esportazione esce dalla cartella di destinazione.")
    if target.suffix.lower() not in _ALLOWED_SUFFIXES:
        raise ValueError("Formato di esportazione non supportato (solo CSV o JSON).")
    return target


def assignment_record(a: Assignment) -> dict[str, str]:
    """Flatten an assignment into the export columns."""
    return dict(zip(CSV_COLUMNS, [
        a.person.kind, a.person.group, a.person.first_name, a.person.last_name, a.role,
        a.competition_name, a.game.home, a.game.away, a.game.date_text, a.game.time_text,
        a.game.city, a.game.field,
    ]))


def _neutralize(value: str) -> str:
    return "'" + value if value.lstrip(" ").startswith(_FORMULA_PREFIXES) else value


def export_assignments(assignments: list[Assignment], path: str | Path) -> Path:
    """Write CSV or JSON according to the suffix. The file name component is sanitised."""
    requested = Path(path)
    target = resolve_output_path(requested.parent, requested.name)
    records = [assignment_record(a) for a in assignments]
    if target.suffix.lower() == ".json":
        target.write_text(json.dumps({"assignments": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, delimiter=";")
            writer.writeheader()
            writer.writerows({k: _neutralize(v) for k, v in r.items()} for r in records)
    return target
