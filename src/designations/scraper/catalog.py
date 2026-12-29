"""Discovery of the competition catalogue from the portal menus."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from itertools import product
from urllib.parse import urlparse, parse_qs
from bs4 import BeautifulSoup

from .client import FIPScraper
from ..text import normalize_name, normalize_text


CATALOG_SCHEMA_VERSION = 3


def catalog_needs_sync(data: dict, max_age_hours: float | None = None) -> bool:
    """True se il catalogo FIP non è inizializzato, è di schema vecchio o è scaduto."""
    meta = data.get("fip_catalog", {}) if isinstance(data.get("fip_catalog"), dict) else {}
    try:
        schema = int(meta.get("schema_version", 0) or 0)
    except Exception:
        schema = 0
    if schema < CATALOG_SCHEMA_VERSION:
        return True
    last = str(meta.get("last_sync_utc", "") or "").strip()
    if not last:
        return True
    if max_age_hours is None:
        try:
            max_age_hours = float(data.get("settings", {}).get("catalog_auto_sync_hours", 168))
        except Exception:
            max_age_hours = 168.0
    if max_age_hours is not None and max_age_hours <= 0:
        return False
    try:
        dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
        return age >= float(max_age_hours or 168.0)
    except Exception:
        return True


@dataclass
class CatalogSyncStats:
    """Counters of one catalogue synchronisation."""
    regions: int = 0
    sources: int = 0
    competitions: int = 0
    new_competitions: int = 0
    updated_competitions: int = 0
    unavailable_sources: int = 0
    errors: int = 0


NATIONAL_SOURCES = [
    {
        "source_id": "national_m",
        "source_label": "Nazionali • Maschile",
        "region": "Nazionale",
        "committee": "Nazionale",
        "gender": "M",
        "params": {
            "group": "campionati-nazionali-maschili",
            "sesso": "M",
            "comitato_codice": "NAZ",
            "regione_codice": "",
        },
    },
    {
        "source_id": "national_f",
        "source_label": "Nazionali • Femminile",
        "region": "Nazionale",
        "committee": "Nazionale",
        "gender": "F",
        "params": {
            "group": "campionati-nazionali-femminili",
            "sesso": "F",
            "comitato_codice": "NAZ",
            "regione_codice": "",
        },
    },
]


def _repair_href(href: str) -> str:
    return (
        str(href or "")
        .replace("&amp;", "&")
        .replace("&#038;", "&")
        .replace("&#38;", "&")
        .replace("®ione_codice=", "&regione_codice=")
    )


def _query_dict(href: str) -> dict[str, str]:
    href = _repair_href(href)
    try:
        raw = parse_qs(urlparse(href).query, keep_blank_values=True)
    except Exception:
        return {}
    return {str(k): str(v[-1]) for k, v in raw.items() if v}


def _stable_source_id(params: dict[str, str], label: str = "") -> str:
    core = json.dumps({"params": sorted((str(k), str(v)) for k, v in params.items()), "label": label}, ensure_ascii=False)
    return "src_" + hashlib.sha1(core.encode("utf-8"), usedforsecurity=False).hexdigest()[:14]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1


def _stable_catalog_id(source_id: str, code: str) -> str:
    raw = f"{source_id}|{code}".encode("utf-8")
    return "fip_" + hashlib.sha1(raw, usedforsecurity=False).hexdigest()[:16]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1


def discover_region_sources(html: str) -> list[dict]:
    """Legge dal portale FIP l'elenco corrente delle regioni e i relativi parametri.

    Non esiste una lista regionale hardcoded: se FIP modifica/aggiunge una voce, la
    sincronizzazione successiva la vede attraverso i link della pagina risultati.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for a in soup.find_all("a", href=True):
        params = _query_dict(str(a.get("href", "")))
        if params.get("group") != "campionati-regionali":
            continue
        region_code = str(params.get("regione_codice", "")).strip()
        committee = str(params.get("comitato_codice", "")).strip()
        if not region_code:
            continue
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if not label:
            continue
        key = (region_code.upper(), committee.upper())
        if key in seen:
            continue
        seen.add(key)
        base = {
            "group": "campionati-regionali",
            "regione_codice": region_code,
            "comitato_codice": committee,
        }
        out.append({
            "region": label,
            "region_code": region_code,
            "committee_code": committee,
            "params": base,
        })
    return out


def _select_meta(select) -> str:
    classes = select.get("class", [])
    if not isinstance(classes, list):
        classes = [classes]
    return normalize_text(" ".join([
        str(select.get("name", "")), str(select.get("id", "")), " ".join(str(x) for x in classes),
    ]))


def _clean_option_label(option) -> str:
    return re.sub(r"\s+", " ", option.get_text(" ", strip=True)).strip()


def _is_search_form_control(tag) -> bool:
    """True se un controllo appartiene al form globale "Cerca una gara".

    La pagina FIP contiene due famiglie di select: i selettori della competizione
    visualizzata (territorio/sesso/campionato/fase/girone) e, più in basso, il form
    generico di ricerca. Quest'ultimo può contenere categorie di sesso/sezione diversa
    e non deve mai alimentare il catalogo della sorgente corrente.
    """
    for parent in getattr(tag, "parents", []):
        if getattr(parent, "name", None) != "form":
            continue
        names = {
            str(x.get("name", "")).strip().lower()
            for x in parent.find_all(["input", "select"])
            if x.get("name")
        }
        text = normalize_text(parent.get_text(" ", strip=True))
        if {"data_singola", "data_da", "data_a"} & names:
            return True
        if {"cognome_arbitro", "numero_gara", "codice_arbitro"} & names:
            return True
        if "cerca una gara" in text and ("cognome arbitro" in text or "numero gara" in text):
            return True
    return False


def _option_pairs(select) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for option in select.find_all("option"):
        value = str(option.get("value", "")).strip()
        label = _clean_option_label(option)
        if not value or not label:
            continue
        key = (value, normalize_text(label))
        if key in seen:
            continue
        seen.add(key)
        out.append((value, label))
    return out


def _looks_like_gender_select(select) -> bool:
    pairs = _option_pairs(select)
    if not pairs:
        return False
    labels = " | ".join(normalize_text(label) for _, label in pairs)
    values = {normalize_text(value) for value, _ in pairs}
    if "campionati maschili" in labels and "campionati femminili" in labels:
        return True
    if "maschile" in labels and "femminile" in labels and values <= {"m", "f", "maschile", "femminile"}:
        return True
    meta = _select_meta(select)
    return ("sesso" in meta or "gender" in meta) and bool({"m", "f"} & values)


def detect_results_gender(html: str) -> str:
    """Rileva il sesso realmente selezionato nel pannello risultati FIP, se esplicito.

    Serve come guard-rail: se FIP ignora/normalizza un parametro ``sesso=F`` e
    restituisce in realtà la pagina maschile, non cataloghiamo categorie maschili
    come femminili (e viceversa). Il form globale "Cerca una gara" è escluso.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    for select in soup.find_all("select"):
        if _is_search_form_control(select) or not _looks_like_gender_select(select):
            continue
        selected = select.find("option", selected=True)
        candidates = [selected] if selected is not None else []
        # Alcuni frontend impostano il value sul select senza attributo selected.
        value = str(select.get("value", "")).strip()
        if value:
            opt = select.find("option", attrs={"value": value})
            if opt is not None:
                candidates.append(opt)
        for opt in candidates:
            if opt is None:
                continue
            text = normalize_text(_clean_option_label(opt))
            val = normalize_text(str(opt.get("value", "")))
            if "femmin" in text or val in {"f", "femminile"}:
                return "F"
            if "maschil" in text or val in {"m", "maschile"}:
                return "M"
    return ""


def _competition_select_score(select) -> int:
    if _is_search_form_control(select) or _looks_like_gender_select(select):
        return -10_000
    meta = _select_meta(select)
    pairs = _option_pairs(select)
    if not pairs:
        return -10_000
    score = 0
    name = normalize_text(str(select.get("name", "")))
    if name == "codice_campionato":
        score += 500
    if "campionat" in meta:
        score += 300
    if select.find("option", selected=True) is not None:
        score += 120
    competition_words = (
        "serie ", "divisione", "under ", "u13", "u14", "u15", "u17", "u19",
        "eccellenza", "gold", "regionale", "coppa", "supercoppa", "promozione",
    )
    score += min(160, 12 * sum(any(w in normalize_text(label) for w in competition_words) for _, label in pairs))
    return score


def _primary_competition_select(soup: BeautifulSoup):
    candidates = [( _competition_select_score(sel), idx, sel) for idx, sel in enumerate(soup.find_all("select"))]
    candidates = [row for row in candidates if row[0] > 0]
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], -row[1]), reverse=True)
    return candidates[0][2]


def infer_competition_gender(label: str, code: str = "") -> str:
    """Inferisce M/F solo quando FIP lo rende esplicito.

    Non inventiamo il sesso per etichette neutre (es. "Serie C"): in quel caso vale
    la sorgente selezionata sul portale. Serve soprattutto a scartare le option globali
    femminili finite accidentalmente in una pagina maschile e viceversa.
    """
    nl = normalize_text(label)
    uc = str(code or "").upper().replace(" ", "")
    if "femmin" in nl:
        return "F"
    if "maschil" in nl:
        return "M"
    if re.search(r"(?:^|[/_-])F(?:$|[/_-])", uc) or re.search(r"U\d+F(?:/|$)", uc):
        return "F"
    if re.search(r"(?:^|[/_-])M(?:$|[/_-])", uc) or re.search(r"U\d+M(?:/|$)", uc):
        return "M"
    return ""


def discover_competition_options(html: str, expected_gender: str = "") -> list[dict[str, str]]:
    """Estrae il *vero* select Campionato della sezione risultati FIP.

    Nelle versioni precedenti venivano letti anche i select del form globale "Cerca una gara"; quel form
    può contenere nazionali, regionali, maschili e femminili insieme e causava righe
    come "U15 femminile — Lombardia • Maschile". Ora viene scelto esclusivamente il
    selettore principale della competizione visualizzata e, quando possibile, le option
    incoerenti col sesso della sorgente vengono scartate.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    select = _primary_competition_select(soup)
    if select is None:
        return []
    field_name = str(select.get("name", "codice_campionato") or "codice_campionato")
    gender = str(expected_gender or "").upper()
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for option in select.find_all("option"):
        value = str(option.get("value", "")).strip()
        label = _clean_option_label(option)
        nlabel = normalize_text(label)
        if not value or not label or nlabel in {"seleziona", "seleziona un campionato", "campionato"} or nlabel.startswith("seleziona "):
            continue
        inferred = infer_competition_gender(label, value)
        if gender in {"M", "F"} and inferred and inferred != gender:
            continue
        key = f"{field_name}\0{value}"
        if key in seen:
            continue
        seen.add(key)
        out.append({"field": field_name, "code": value, "label": label, "gender_hint": inferred})
    return out


def _territorial_select_score(select, *, before_competition: bool = False) -> int:
    if _is_search_form_control(select) or _looks_like_gender_select(select):
        return -10_000
    meta = _select_meta(select)
    if any(word in meta for word in ("campionat", "fase", "girone", "giornata")):
        return -10_000
    pairs = _option_pairs(select)
    if not pairs or len(pairs) > 80:
        return -10_000
    score = 0
    if any(word in meta for word in ("comitato", "provincia", "delegaz", "territorial")):
        score += 500
    name = normalize_text(str(select.get("name", "")))
    if name in {"comitato_codice", "provincia", "codice_comitato"}:
        score += 300
    if before_competition:
        score += 100
    # I codici FIP territoriali sono normalmente Rxx/Cxx; è solo un segnale, non un requisito.
    if sum(1 for value, _ in pairs if re.fullmatch(r"[RC][A-Z0-9]{1,5}", value.upper())) >= max(1, len(pairs)//2):
        score += 160
    if select.find("option", selected=True) is not None:
        score += 60
    return score


def discover_committee_variants(html: str, base_params: dict[str, str]) -> list[dict]:
    """Scopre comitati/delegazioni territoriali dal blocco risultati, non dal form di ricerca.

    FIP può mostrare un selettore come "MILANO" prima di sesso/campionato anche con
    markup poco descrittivo. Oltre a name/id/class usiamo quindi posizione e forma dei
    valori. Comune a tutte le regioni: la sorgente regionale base rimane sempre inclusa.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    selects = [sel for sel in soup.find_all("select") if not _is_search_form_control(sel)]
    comp_sel = _primary_competition_select(soup)
    comp_idx = selects.index(comp_sel) if comp_sel in selects else len(selects)

    scored: list[tuple[int, object]] = []
    for idx, select in enumerate(selects):
        score = _territorial_select_score(select, before_competition=(idx < comp_idx))
        if score > 0:
            scored.append((score, select))
    scored.sort(key=lambda x: x[0], reverse=True)

    # Una dimensione territoriale è sufficiente nell'attuale portale; se FIP ne
    # introducesse due esplicite, manteniamo al massimo le due migliori.
    dimensions: list[tuple[str, list[tuple[str, str]]]] = []
    for _, select in scored[:2]:
        meta = _select_meta(select)
        name = str(select.get("name", "")).strip()
        if not name or normalize_text(name) in {"sesso", "gender"}:
            name = "comitato_codice"
        vals: list[tuple[str, str]] = []
        seen_vals: set[str] = set()
        for value, label in _option_pairs(select):
            nl = normalize_text(label)
            if nl in {"seleziona", "tutti", "tutte", "provincia", "comitato", "regione"} or nl.startswith("seleziona "):
                continue
            if value in seen_vals:
                continue
            # Non aggiungiamo come variante la stessa sorgente regionale di base.
            if name == "comitato_codice" and value == str(base_params.get("comitato_codice", "")):
                continue
            seen_vals.add(value)
            vals.append((value, label))
        if vals:
            dimensions.append((name, vals))

    variants = [{"params": dict(base_params), "committee_label": ""}]
    if not dimensions:
        return variants

    combos = product(*[vals for _, vals in dimensions])
    for combo in combos:
        params = dict(base_params)
        labels: list[str] = []
        for (field_name, _), (value, label) in zip(dimensions, combo):
            params[field_name] = value
            labels.append(label)
        variants.append({"params": params, "committee_label": " / ".join(labels)})
        if len(variants) >= 100:
            break

    unique: list[dict] = []
    seen: set[tuple[tuple[str, str], ...]] = set()
    for item in variants:
        key = tuple(sorted((str(k), str(v)) for k, v in item["params"].items()))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _source_descriptor(region: str, committee: str, gender: str, params: dict[str, str]) -> dict:
    sex_label = "Maschile" if gender == "M" else "Femminile"
    pieces = [region]
    if committee and normalize_text(committee) != normalize_text(region):
        pieces.append(committee)
    pieces.append(sex_label)
    label = " • ".join(pieces)
    return {
        "source_id": _stable_source_id(params, label),
        "source_label": label,
        "region": region,
        "region_code": str(params.get("regione_codice", "")),
        "committee": committee,
        "gender": gender,
        "params": copy.deepcopy(params),
    }


def _catalog_family_key(source: dict, code: str) -> str:
    gender = str(source.get("gender", "")).upper()
    region = str(source.get("region", "")).strip()
    region_code = str(source.get("region_code", "") or source.get("params", {}).get("regione_codice", "")).strip()
    if normalize_text(region) == "nazionale" or str(source.get("params", {}).get("group", "")).startswith("campionati-nazionali"):
        territory = "NAZIONALE"
    else:
        territory = region_code.upper() or normalize_name(region)
    return f"{territory}|{gender}|{str(code).strip()}"


def _competition_record(source: dict, option: dict[str, str]) -> dict:
    code = str(option["code"]).strip()
    source_id = str(source["source_id"])
    label = str(option["label"]).strip()
    region = str(source.get("region", ""))
    committee = str(source.get("committee", ""))
    gender = str(source.get("gender", "")).upper()
    family_key = _catalog_family_key(source, code)
    region_label = "Nazionali" if normalize_text(region) == "nazionale" else region
    source_label = f"{region_label} • {'Maschile' if gender == 'M' else 'Femminile'}"
    context_aliases = [label]
    if region and normalize_text(region) != "nazionale":
        context_aliases.extend([f"*{region}*{label}*", f"*comitato regionale {region}*{label}*"])
    if committee and normalize_text(committee) not in {normalize_text(region), "nazionale"}:
        context_aliases.append(f"*{committee}*{label}*")
    stable_id = "fip_" + hashlib.sha1(family_key.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
    source_entry = {
        "source_id": source_id,
        "source_label": str(source.get("source_label", "")),
        "region": region,
        "region_code": str(source.get("region_code", "")),
        "committee": committee,
        "gender": gender,
        "params": copy.deepcopy(source["params"]),
    }
    return {
        "id": stable_id,
        "name": label,
        "enabled": False,
        "aliases": list(dict.fromkeys(x for x in context_aliases if x)),
        "fip_scope": "DYNAMIC",
        "fip_code": code,
        "fip_field": str(option.get("field", "codice_campionato") or "codice_campionato"),
        "fip_params": copy.deepcopy(source["params"]),
        "fip_sources": [source_entry],
        "source_id": source_id,
        "source_label": source_label,
        "source_region": region,
        "source_region_code": str(source.get("region_code", "")),
        "source_committee": "",
        "source_gender": gender,
        "catalog_origin": "FIP",
        "catalog_key": family_key,
        "catalog_available": True,
    }


def collapse_competition_records(records: list[dict]) -> list[dict]:
    """Unifica la stessa categoria regionale tra più comitati FIP.

    Il catalogo utente deve mostrare "Lombardia → Maschile → U17 Eccellenza" una
    sola volta, pur conservando tutte le sorgenti (Milano/Varese/...) che il motore
    UdC deve interrogare per non perdere gare.
    """
    grouped: dict[str, dict] = {}
    for record in records:
        key = str(record.get("catalog_key", ""))
        if not key:
            continue
        if key not in grouped:
            grouped[key] = copy.deepcopy(record)
            continue
        dst = grouped[key]
        dst["aliases"] = list(dict.fromkeys(list(dst.get("aliases", [])) + list(record.get("aliases", []))))
        known = {tuple(sorted((str(k), str(v)) for k, v in src.get("params", {}).items())) for src in dst.get("fip_sources", [])}
        for src in record.get("fip_sources", []):
            sk = tuple(sorted((str(k), str(v)) for k, v in src.get("params", {}).items()))
            if sk not in known:
                known.add(sk)
                dst.setdefault("fip_sources", []).append(copy.deepcopy(src))
        # Preferiamo il nome più descrittivo (quello che esplicita sesso/Kellogg's ecc.).
        if len(str(record.get("name", ""))) > len(str(dst.get("name", ""))):
            dst["name"] = record.get("name", dst.get("name"))
    for item in grouped.values():
        sources = item.get("fip_sources", [])
        # Parametri primari: sorgente regionale base se esiste, altrimenti la prima.
        primary = next((src for src in sources if not str(src.get("committee", "")).strip()), sources[0] if sources else None)
        if primary:
            item["fip_params"] = copy.deepcopy(primary.get("params", {}))
            item["source_id"] = str(primary.get("source_id", item.get("source_id", "")))
        committees = sorted({str(src.get("committee", "")).strip() for src in sources if str(src.get("committee", "")).strip()})
        item["source_committee"] = committees[0] if len(committees) == 1 else (f"{len(committees)} comitati" if committees else "")
    return list(grouped.values())

def _old_scope_matches_source(scope: str, discovered: dict) -> bool:
    scope = str(scope or "AUTO").upper()
    params = discovered.get("fip_params", {})
    group = str(params.get("group", ""))
    sex = str(params.get("sesso", ""))
    region = normalize_text(str(discovered.get("source_region", "")))
    if scope == "NATIONAL_M":
        return group == "campionati-nazionali-maschili" and sex == "M"
    if scope == "NATIONAL_F":
        return group == "campionati-nazionali-femminili" and sex == "F"
    if scope == "LOMBARDIA_M":
        return region == "lombardia" and sex == "M"
    if scope == "LOMBARDIA_F":
        return region == "lombardia" and sex == "F"
    return False


def _alias_matches_label(comp: dict, label: str) -> bool:
    nlabel = normalize_text(label)
    for alias in [str(comp.get("name", ""))] + [str(x) for x in comp.get("aliases", [])]:
        na = normalize_text(alias).replace("*", "").strip()
        if not na:
            continue
        if na == nlabel or na in nlabel or nlabel in na:
            return True
    return False


def _same_dynamic_family(candidate: dict, item: dict) -> bool:
    if str(candidate.get("catalog_origin", "")) != "FIP":
        return False
    if normalize_text(str(candidate.get("fip_code", ""))) != normalize_text(str(item.get("fip_code", ""))):
        return False
    if normalize_text(str(candidate.get("source_region", ""))) != normalize_text(str(item.get("source_region", ""))):
        return False
    if str(candidate.get("source_gender", "")).upper() != str(item.get("source_gender", "")).upper():
        return False
    return _alias_matches_label(candidate, str(item.get("name", "")))


def _merge_user_state(target: dict, source: dict) -> None:
    target["enabled"] = bool(target.get("enabled", False) or source.get("enabled", False))
    target["aliases"] = list(dict.fromkeys(list(target.get("aliases", [])) + list(source.get("aliases", []))))


def merge_catalog_into_data(data: dict, sources: list[dict], discovered: list[dict]) -> tuple[dict, CatalogSyncStats]:
    """Unisce il catalogo FIP correggendo anche i record difettosi delle versioni precedenti.

    Conserva stato attivo e filtri persona, ma accorpa i duplicati per comitato e
    rimuove le righe chiaramente contaminate dal form globale di ricerca (ad esempio
    una categoria FEMMINILE sotto una sorgente Maschile o una nazionale duplicata
    dentro una regione).
    """
    result = copy.deepcopy(data)
    comps = result.setdefault("competitions", [])
    stats = CatalogSyncStats(sources=len(sources), competitions=len(discovered))
    stats.regions = len({normalize_text(str(s.get("region", ""))) for s in sources if normalize_text(str(s.get("region", ""))) not in {"", "nazionale"}})

    by_key = {str(c.get("catalog_key", "")): c for c in comps if c.get("catalog_key")}
    by_id = {str(c.get("id", "")): c for c in comps}
    touched_ids: set[str] = set()

    for item in discovered:
        existing = by_key.get(str(item.get("catalog_key", ""))) or by_id.get(str(item.get("id", "")))
        if existing is None:
            # Migrazione cataloghi precedenti: allora l'id dipendeva anche dal singolo comitato.
            existing = next((c for c in comps if _same_dynamic_family(c, item)), None)

        if existing is None:
            code = normalize_text(str(item.get("fip_code", "")))
            # Migrazione dei vecchi campionati standard: stesso codice + vecchia sorgente.
            for candidate in comps:
                if str(candidate.get("catalog_origin", "")) == "FIP":
                    continue
                old_code = normalize_text(str(candidate.get("fip_code", "")))
                if old_code and code and old_code == code and _old_scope_matches_source(str(candidate.get("fip_scope", "AUTO")), item):
                    existing = candidate
                    break
            if existing is None:
                for candidate in comps:
                    if str(candidate.get("catalog_origin", "")) == "FIP":
                        continue
                    scope = str(candidate.get("fip_scope", "AUTO"))
                    if scope == "AUTO" or not _old_scope_matches_source(scope, item):
                        continue
                    if _alias_matches_label(candidate, str(item.get("name", ""))):
                        existing = candidate
                        break

        if existing is None:
            comps.append(copy.deepcopy(item))
            existing = comps[-1]
            by_id[str(existing["id"])] = existing
            by_key[str(existing.get("catalog_key", ""))] = existing
            stats.new_competitions += 1
        else:
            keep_id = existing.get("id")
            keep_name = existing.get("name")
            keep_enabled = existing.get("enabled", True)
            keep_aliases = list(existing.get("aliases", []))
            existing.update(copy.deepcopy(item))
            existing["id"] = keep_id
            # Per le categorie già personalizzate conserviamo il nome utente; per i
            # vecchi record FIP preferiamo invece il nome corrente del portale.
            if str(existing.get("catalog_origin", "")) == "FIP":
                existing["name"] = item["name"]
            else:
                existing["name"] = keep_name or item["name"]
            existing["enabled"] = keep_enabled
            existing["aliases"] = list(dict.fromkeys(keep_aliases + list(item.get("aliases", []))))
            stats.updated_competitions += 1

        existing.pop("catalog_invalid_reason", None)
        existing["last_seen_fip"] = datetime.now(timezone.utc).isoformat()
        existing["catalog_available"] = True
        touched_ids.add(str(existing.get("id")))
        by_key[str(existing.get("catalog_key", ""))] = existing

    # Indice dei record correnti, utile per rimuovere i duplicati auto-generati delle versioni precedenti.
    current = [c for c in comps if str(c.get("id")) in touched_ids]
    replacements: dict[str, str] = {}
    to_remove: set[str] = set()

    for comp in list(comps):
        cid = str(comp.get("id", ""))
        if comp.get("catalog_origin") != "FIP" or cid in touched_ids:
            continue
        code = normalize_text(str(comp.get("fip_code", "")))
        label = str(comp.get("name", ""))
        source_gender = str(comp.get("source_gender", "")).upper()
        inferred_gender = infer_competition_gender(label, str(comp.get("fip_code", "")))

        # Cerca la versione corrente dello stesso codice/nome. Questo copre sia
        # l'accorpamento dei vecchi comitati sia nazionali finiti per errore nelle regioni.
        candidates = [
            cur for cur in current
            if code and normalize_text(str(cur.get("fip_code", ""))) == code
            and (_alias_matches_label(cur, label) or _alias_matches_label(comp, str(cur.get("name", ""))))
        ]
        if inferred_gender:
            same_gender = [cur for cur in candidates if str(cur.get("source_gender", "")).upper() == inferred_gender]
            if same_gender:
                candidates = same_gender
        if candidates:
            # Preferisci stesso territorio, altrimenti la sorgente coerente col sesso.
            same_region = [cur for cur in candidates if normalize_text(str(cur.get("source_region", ""))) == normalize_text(str(comp.get("source_region", "")))]
            target = (same_region or candidates)[0]
            _merge_user_state(target, comp)
            replacements[cid] = str(target.get("id"))
            to_remove.add(cid)
            continue

        # Un record femminile sotto Maschile (o viceversa) è certamente spazzatura
        # del vecchio parser: non va più scansionato né mostrato come categoria valida.
        if inferred_gender and source_gender and inferred_gender != source_gender:
            # Questo record non rappresenta una categoria stagionale scomparsa: è un
            # artefatto certo del vecchio parser (es. U15 FEMMINILE sotto sorgente
            # Maschile). Lo eliminiamo dal catalogo per non mostrarlo più all'utente.
            to_remove.add(cid)
        else:
            # Categoria stagionale non presente nell'ultima sincronizzazione: la
            # conserviamo per non perdere filtri, ma il motore UdC la salta finché
            # FIP non la ripubblica.
            comp["catalog_available"] = False

    if replacements:
        for person in result.get("people", []):
            new_ids: list[str] = []
            for old_id in person.get("competition_ids", []):
                new_id = replacements.get(str(old_id), str(old_id))
                if new_id not in new_ids:
                    new_ids.append(new_id)
            person["competition_ids"] = new_ids
    if to_remove:
        result["competitions"] = comps = [c for c in comps if str(c.get("id", "")) not in to_remove]
        valid_ids = {str(c.get("id", "")) for c in comps}
        for person in result.get("people", []):
            person["competition_ids"] = [str(cid) for cid in person.get("competition_ids", []) if str(cid) in valid_ids]

    result["fip_catalog"] = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "last_sync_utc": datetime.now(timezone.utc).isoformat(),
        "source_count": len(sources),
        "competition_count": len(discovered),
        "sources": copy.deepcopy(sources),
    }
    return result, stats

def _source_gender_word(gender: str) -> str:
    return "femminile" if str(gender).upper() == "F" else "maschile"


def sync_fip_catalog(
    data: dict,
    *,
    timeout_seconds: float = 20.0,
    request_delay_seconds: float = 0.15,
    log: Callable[[str, str], None] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    client_factory: Callable[..., FIPScraper] | None = None,
) -> tuple[dict, CatalogSyncStats]:
    """Scopre catalogo nazionale + tutte le regioni/comitati direttamente da FIP.

    L'algoritmo non contiene l'elenco delle categorie: legge i ``select`` correnti.
    Questo è il punto che rende la sincronizzazione resistente a Supercoppe/Coppe/Kellogg's e
    categorie aggiunte dopo la distribuzione del software.
    """
    scraper = (client_factory or FIPScraper)(timeout_seconds, min_interval=request_delay_seconds)
    stats = CatalogSyncStats()
    sources: list[dict] = []
    discovered: list[dict] = []
    source_keys: set[tuple[tuple[str, str], ...]] = set()
    page_cache: dict[tuple[tuple[str, str], ...], tuple[object, object, str]] = {}

    def fetch_cached(params: dict[str, str], strategy: str):
        key = tuple(sorted((str(k), str(v)) for k, v in params.items()))
        if key in page_cache:
            return page_cache[key]
        value = scraper.fetch_params(dict(params), strategy)
        page_cache[key] = value
        return value

    def add_source(source: dict, html: str = "") -> None:
        params = {str(k): str(v) for k, v in source.get("params", {}).items()}
        key = tuple(sorted(params.items()))
        if key in source_keys:
            return
        source_keys.add(key)
        sources.append(source)
        options = discover_competition_options(html, str(source.get("gender", "")))
        for option in options:
            discovered.append(_competition_record(source, option))

    # Nazionali M/F.
    tasks_done = 0
    for source in NATIONAL_SOURCES:
        games, attempt, html = fetch_cached(dict(source["params"]), f"catalogo {source['source_label']}")
        del games
        if attempt.error:
            stats.errors += 1
            if log:
                log("ERROR", f"Catalogo {source['source_label']}: {attempt.error}")
        else:
            if log:
                log("INFO", f"Catalogo {source['source_label']} | HTTP {attempt.status_code} | {attempt.bytes_count} byte")
            add_source(copy.deepcopy(source), html)
        tasks_done += 1
        if progress:
            progress(tasks_done, 2, source["source_label"])

    # Indice di tutte le regioni. Questa è l'unica richiesta necessaria per sapere
    # quali regioni esistono oggi sul portale.
    _, attempt_root, regions_html = fetch_cached({"group": "campionati-regionali"}, "catalogo regioni")
    if attempt_root.error:
        stats.errors += 1
        if log:
            log("ERROR", f"Catalogo regioni: {attempt_root.error}")
        merged, merged_stats = merge_catalog_into_data(data, sources, discovered)
        merged_stats.errors = stats.errors
        return merged, merged_stats

    regions = discover_region_sources(regions_html)
    stats.regions = len(regions)
    if log:
        log("INFO", f"Catalogo FIP: {len(regions)} regioni rilevate automaticamente.")

    total_estimate = 2 + max(1, len(regions) * 3)
    tasks_done = 2

    for region in regions:
        region_name = str(region["region"])
        base = dict(region["params"])
        # Una pagina neutra serve a scoprire eventuali comitati/delegazioni provinciali.
        _, attempt_region, html_region = fetch_cached(base, f"catalogo {region_name}")
        if attempt_region.error:
            stats.errors += 1
            if log:
                log("ERROR", f"Catalogo {region_name}: {attempt_region.error}")
            continue

        variants = discover_committee_variants(html_region, base)
        # Anche le pagine M/F possono esporre il selettore territoriale in modo più
        # completo; uniamo eventuali varianti scoperte lì.
        for gender in ("M", "F"):
            probe_params = dict(base)
            probe_params["sesso"] = gender
            _, probe_attempt, probe_html = fetch_cached(probe_params, f"catalogo {region_name} {'M' if gender == 'M' else 'F'}")
            if not probe_attempt.error:
                more = discover_committee_variants(probe_html, base)
                known = {tuple(sorted(v["params"].items())) for v in variants}
                for v in more:
                    k = tuple(sorted(v["params"].items()))
                    if k not in known:
                        known.add(k)
                        variants.append(v)

        # Ogni variante territoriale viene interrogata per entrambi i sessi.
        for variant in variants:
            committee_label = str(variant.get("committee_label", ""))
            for gender in ("M", "F"):
                params = dict(variant["params"])
                params["sesso"] = gender
                descriptor = _source_descriptor(region_name, committee_label, gender, params)
                _, att, html = fetch_cached(params, f"catalogo {descriptor['source_label']}")
                if att.error:
                    stats.errors += 1
                    stats.unavailable_sources += 1
                    if log:
                        log("WARN", f"Catalogo {descriptor['source_label']}: {att.error}")
                    continue
                page_gender = detect_results_gender(html)
                if page_gender and page_gender != gender:
                    stats.unavailable_sources += 1
                    if log:
                        log("WARN", f"Catalogo {descriptor['source_label']}: FIP ha restituito una pagina {_source_gender_word(page_gender)}; sorgente ignorata per evitare categorie con sesso errato.")
                    continue
                options = discover_competition_options(html, gender)
                # Non memorizziamo sorgenti vuote: alcune combinazioni provincia/sesso
                # non hanno competizioni in quella stagione.
                if options:
                    key = tuple(sorted(params.items()))
                    if key not in source_keys:
                        source_keys.add(key)
                        sources.append(descriptor)
                        for option in options:
                            discovered.append(_competition_record(descriptor, option))
                    if log:
                        log("INFO", f"{descriptor['source_label']}: {len(options)} categorie FIP")

        tasks_done += 3
        if progress:
            progress(min(tasks_done, total_estimate), total_estimate, f"Catalogo: {region_name}")

    # La stessa categoria può comparire nella sorgente regionale base e in più
    # comitati provinciali. In UI è una sola categoria; il motore conserva tutte le
    # sorgenti interne da scandire.
    unique_discovered = collapse_competition_records(discovered)

    merged, merged_stats = merge_catalog_into_data(data, sources, unique_discovered)
    merged_stats.errors = stats.errors
    merged_stats.unavailable_sources = stats.unavailable_sources
    if log:
        log(
            "INFO",
            f"Catalogo FIP sincronizzato: {merged_stats.regions} regioni, {merged_stats.sources} sorgenti, "
            f"{merged_stats.competitions} categorie; nuove {merged_stats.new_competitions}.",
        )
    return merged, merged_stats
