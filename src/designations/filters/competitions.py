"""Competition identification and territory rules."""
from __future__ import annotations

import hashlib
import re
from typing import Iterable

from ..models import Person
from ..text import _alias_to_regex, normalize_text


def competition_display_name(comp: dict) -> str:
    """Nome leggibile e non ambiguo per risultati provenienti dal catalogo FIP.

    La stessa etichetta (es. SERIE C, U17 REGIONALE) può esistere in più regioni
    o comitati. Nei risultati mostriamo quindi il contesto scoperto dal portale.
    """
    name = str(comp.get("name", "")).strip() or "Campionato FIP"
    if comp.get("catalog_origin") != "FIP":
        return name
    region = str(comp.get("source_region", "") or "").strip()
    gender = str(comp.get("source_gender", "") or "").upper()
    params = comp.get("fip_params", {}) if isinstance(comp.get("fip_params"), dict) else {}
    group = str(params.get("group", ""))
    if normalize_text(region) in {"nazionale", "nazionali"} or group.startswith("campionati-nazionali"):
        source = "Nazionali"
    else:
        source = region
    if source and gender in {"M", "F"}:
        source = f"{source} • {'Maschile' if gender == 'M' else 'Femminile'}"
    if not source:
        source = str(comp.get("source_label", "")).strip()
    if source and normalize_text(source) not in normalize_text(name):
        return f"{name} — {source}"
    return name


def identify_competition(championship_raw: str, competitions: Iterable[dict]) -> tuple[str, str] | None:
    """Riconosce il campionato scegliendo il match più specifico.

    Il catalogo può contenere la stessa categoria in più regioni (es.
    Serie C Lombardia, Veneto, Piemonte). Per questo non basta più restituire il
    primo alias trovato: premiamo i match contestuali con regione/comitato.
    """
    hay = normalize_text(championship_raw)
    if not hay:
        return None
    best: tuple[int, str, str] | None = None
    for comp in competitions:
        if not _competition_is_searchable(comp):
            continue
        score = 0
        aliases = [comp.get("name", "")] + list(comp.get("aliases", []))
        for alias in aliases:
            if not alias:
                continue
            try:
                if _alias_to_regex(str(alias)).search(hay):
                    cleaned = normalize_text(str(alias)).replace("*", "").strip()
                    score = max(score, 1000 + len(cleaned))
            except re.error:
                continue
        if score <= 0:
            continue
        region = normalize_text(str(comp.get("source_region", "")))
        committee = normalize_text(str(comp.get("source_committee", "")))
        source_label = normalize_text(str(comp.get("source_label", "")))
        if region and region != "nazionale" and region in hay:
            score += 6000
        if committee and committee != region and committee in hay:
            score += 3500
        if "nazional" in source_label and "nazional" in hay:
            score += 5000
        gender = str(comp.get("source_gender", "")).upper()
        if gender == "F" and (" femmin" in hay or re.search(r"\bf\b", hay)):
            score += 800
        if gender == "M" and (" maschil" in hay or re.search(r"\bm\b", hay)):
            score += 400
        candidate = (score, str(comp["id"]), competition_display_name(comp))
        if best is None or candidate[0] > best[0]:
            best = candidate
    return (best[1], best[2]) if best else None


def fallback_competition_from_raw(championship_raw: str) -> tuple[str, str]:
    """Crea un'identità stabile per una categoria FIP non ancora nel catalogo.

    Serve soprattutto agli arbitri con 'Tutte le categorie FIP': se FIP aggiunge
    una coppa/categoria dopo il deploy, la designazione viene mostrata comunque e
    non viene persa in attesa della successiva sincronizzazione catalogo.
    """
    raw = re.sub(r"\s+", " ", championship_raw or "").strip() or "Campionato FIP non classificato"
    digest = hashlib.sha1(normalize_text(raw).encode("utf-8"), usedforsecurity=False).hexdigest()[:14]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
    # Togliamo solo il prefisso numerico gara/comitato quando presente; conserviamo
    # il resto perché è la descrizione più fedele disponibile dal portale.
    name = re.sub(r"^\d{3,8}\s*-\s*", "", raw).strip()
    if len(name) > 140:
        name = name[:137].rstrip() + "..."
    return f"fip_unknown_{digest}", name


def person_accepts_competition(person: Person, comp_id: str) -> bool:
    """Return True if the person's filters include the competition."""
    return person.all_competitions or comp_id in set(person.competition_ids)


def _competition_is_searchable(comp: dict) -> bool:
    """True quando una categoria può essere interrogata senza perdere correttezza.

    ``enabled`` NON fa parte di questa decisione. Lo stato globale è
    soltanto un aiuto di organizzazione nel catalogo: i filtri della singola persona
    hanno precedenza. In particolare, "Tutti" per un UdC significa davvero tutte
    le categorie FIP disponibili, comprese quelle scoperte dopo il deploy.
    """
    if comp.get("catalog_invalid_reason"):
        return False
    if comp.get("catalog_origin") == "FIP" and not comp.get("catalog_available", True):
        return False
    return True


def _legacy_scope_identity(comp: dict) -> tuple[str, str]:
    """Territorio/sesso stabile per record legacy privi di catalog_key."""
    scope = str(comp.get("fip_scope", "AUTO") or "AUTO").upper()
    if scope == "NATIONAL_M":
        return "NAZIONALE", "M"
    if scope == "NATIONAL_F":
        return "NAZIONALE", "F"
    if scope == "LOMBARDIA_M":
        return "LOMBARDIA", "M"
    if scope == "LOMBARDIA_F":
        return "LOMBARDIA", "F"
    region = normalize_text(str(comp.get("source_region", "") or ""))
    gender = str(comp.get("source_gender", "") or "").upper()
    return (region.upper() if region else "AUTO"), gender


def territory_key(value: str) -> str:
    """Confronto stabile di nomi territoriali con trattini, apostrofi e accenti."""
    return re.sub(r"[^a-z0-9]", "", normalize_text(str(value)))


def competition_territory(comp: dict) -> str:
    """Territorio amministrativo FIP della competizione; mai dedotto dalla sede gara.

    La U19 Eccellenza delle squadre lombarde resta NAZIONALE; la U19 Gold
    della Lombardia resta LOMBARDIA. La localita della palestra non cambia l'ambito.
    """
    scope = str(comp.get("fip_scope", "") or "").upper()
    if scope.startswith("NATIONAL_"):
        return "NAZIONALE"
    if scope.startswith("LOMBARDIA_"):
        return "LOMBARDIA"
    source = normalize_text(str(comp.get("source_region", "") or ""))
    params = comp.get("fip_params", {})
    if not isinstance(params, dict):
        params = {}
    group = str(params.get("group", ""))
    if source in {"nazionale", "nazionali"} or group.startswith("campionati-nazionali"):
        return "NAZIONALE"
    if source:
        return source.upper()
    # Una categoria legacy AUTO non e una prova di competenza territoriale.
    return ""


def _person_accepts_planned_competition(person: Person, comp: dict) -> bool:
    if person.kind == "UDC" and person.territories:
        territory = competition_territory(comp)
        if not territory:
            return False
        selected = {territory_key(x) for x in person.territories}
        return "*" in selected or territory_key(territory) in selected
    if person.all_competitions:
        return True
    selected = set(person.competition_ids)
    ids = {str(x) for x in comp.get("_planner_ids", [str(comp.get("id", ""))])}
    return bool(selected & ids)
