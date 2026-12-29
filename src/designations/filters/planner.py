"""Deduplication of competitions before a table-official scan."""
from __future__ import annotations

import copy
import re
from dataclasses import field

from .competitions import _competition_is_searchable, _legacy_scope_identity
from ..text import _alias_to_regex, normalize_text


def _competition_planner_key(comp: dict) -> str:
    """Identità semantica usata solo dal planner UdC.

    Serve a non scandire due volte la stessa categoria quando nel file dati convivono
    ancora un record legacy e il record dinamico scoperto dal catalogo FIP.
    """
    catalog_key = str(comp.get("catalog_key", "") or "").strip()
    if catalog_key:
        return "CAT:" + catalog_key
    territory, gender = _legacy_scope_identity(comp)
    code = normalize_text(str(comp.get("fip_code", "") or ""))
    if code:
        return f"CODE:{territory}|{gender}|{code}"
    # Per record manuali senza codice non rischiamo fusioni aggressive: nome + ambito.
    name = normalize_text(str(comp.get("name", "") or ""))
    return f"NAME:{territory}|{gender}|{name}|{str(comp.get('id',''))}"


def _planner_region_gender(comp: dict) -> tuple[str, str]:
    region = normalize_text(str(comp.get("source_region", "") or ""))
    gender = str(comp.get("source_gender", "") or "").upper()
    if region:
        return region, gender
    territory, legacy_gender = _legacy_scope_identity(comp)
    return normalize_text(territory), gender or legacy_gender


def _planner_labels_match(a: dict, b: dict) -> bool:
    names_a = [str(a.get("name", ""))] + [str(x) for x in a.get("aliases", [])]
    names_b = [str(b.get("name", ""))] + [str(x) for x in b.get("aliases", [])]
    for left in names_a:
        if not left:
            continue
        try:
            rx = _alias_to_regex(left)
        except re.error:
            continue
        for right in names_b:
            nr = normalize_text(right)
            if nr and rx.search(nr):
                return True
    for left in names_b:
        if not left:
            continue
        try:
            rx = _alias_to_regex(left)
        except re.error:
            continue
        for right in names_a:
            nr = normalize_text(right)
            if nr and rx.search(nr):
                return True
    return False


def _planner_can_merge(a: dict, b: dict) -> bool:
    if str(a.get("id", "")) == str(b.get("id", "")):
        return True
    ka = str(a.get("catalog_key", "") or "")
    kb = str(b.get("catalog_key", "") or "")
    if ka and kb:
        return ka == kb

    ra, ga = _planner_region_gender(a)
    rb, gb = _planner_region_gender(b)
    if ga and gb and ga != gb:
        return False
    # Non fondiamo un record AUTO privo di territorio con una categoria regionale:
    # la stessa U17 può esistere in molte regioni.
    if ra and rb and ra not in {"auto"} and rb not in {"auto"} and ra != rb:
        return False
    if "auto" in {ra, rb} and ra != rb:
        return False

    ca = normalize_text(str(a.get("fip_code", "") or ""))
    cb = normalize_text(str(b.get("fip_code", "") or ""))
    if ca and cb and ca != cb:
        return False
    if ca and cb and ca == cb:
        return True

    # Caso chiave di migrazione: record legacy senza codice + record dinamico
    # completo (es. U17 ECCELLENZA Lombardia). Richiediamo compatibilità territorio
    # e un match forte tra nome/alias per evitare fusioni tra categorie diverse.
    if (a.get("catalog_origin") == "FIP") != (b.get("catalog_origin") == "FIP"):
        return _planner_labels_match(a, b)
    return False


def _merge_planner_competitions(competitions: list[dict]) -> list[dict]:
    """Vista canonica per la ricerca UdC, robusta alle migrazioni incomplete."""
    import copy
    planned: list[dict] = []

    def source_signature(src: dict) -> tuple[tuple[str, str], ...]:
        params = src.get("params", {}) if isinstance(src, dict) else {}
        if not isinstance(params, dict):
            params = {}
        return tuple(sorted((str(k), str(v)) for k, v in params.items()))

    # Prima i record dinamici: contengono la mappa sorgenti più ricca (RLO, CMI...).
    ordered = sorted(
        [c for c in competitions if _competition_is_searchable(c)],
        key=lambda c: 0 if str(c.get("catalog_origin", "")) == "FIP" else 1,
    )
    for original in ordered:
        comp = copy.deepcopy(original)
        comp["_planner_ids"] = [str(comp.get("id", ""))]
        dst = next((x for x in planned if _planner_can_merge(x, comp)), None)
        if dst is None:
            planned.append(comp)
            continue

        dst["_planner_ids"] = list(dict.fromkeys(list(dst.get("_planner_ids", [])) + list(comp.get("_planner_ids", []))))
        dst["aliases"] = list(dict.fromkeys(list(dst.get("aliases", [])) + list(comp.get("aliases", []))))
        for field in ("fip_code", "fip_field", "fip_params", "source_id", "source_label", "source_region", "source_region_code", "source_committee", "source_gender", "catalog_key"):
            if not dst.get(field) and comp.get(field):
                dst[field] = copy.deepcopy(comp.get(field))

        existing_sources = list(dst.get("fip_sources", [])) if isinstance(dst.get("fip_sources"), list) else []
        known = {source_signature(x) for x in existing_sources}
        for src in comp.get("fip_sources", []) if isinstance(comp.get("fip_sources"), list) else []:
            sig = source_signature(src)
            if sig and sig not in known:
                known.add(sig); existing_sources.append(copy.deepcopy(src))
        dst["fip_sources"] = existing_sources
        # Se il record dinamico è il dst (caso normale) manteniamo il suo nome/sorgente.
        # Se invece il dst era legacy e comp dinamico, promuoviamo i metadati dinamici.
        if str(comp.get("catalog_origin", "")) == "FIP" and str(dst.get("catalog_origin", "")) != "FIP":
            for field in ("name", "fip_scope", "catalog_origin", "catalog_available", "source_label", "source_region", "source_region_code", "source_committee", "source_gender", "catalog_key", "fip_params", "fip_code", "fip_field"):
                if comp.get(field) not in (None, "", []):
                    dst[field] = copy.deepcopy(comp.get(field))

    # I vecchi record AUTO senza codice (es. U19 Eccellenza generico) erano
    # scorciatoie pre-catalogo e non identificano un territorio. Quando il catalogo
    # dinamico esiste, li usiamo come alias di selezione sulle categorie FIP
    # corrispondenti invece di scandire una pagina legacy ambigua in più.
    to_remove: list[dict] = []
    dynamic_rows = [x for x in planned if str(x.get("catalog_origin", "")) == "FIP"]
    for legacy in [x for x in planned if str(x.get("catalog_origin", "")) != "FIP"]:
        region, _gender = _planner_region_gender(legacy)
        if region != "auto" or str(legacy.get("fip_code", "") or "").strip():
            continue
        matches = [d for d in dynamic_rows if _planner_labels_match(legacy, d)]
        if not matches:
            continue
        for dst in matches:
            dst["_planner_ids"] = list(dict.fromkeys(list(dst.get("_planner_ids", [])) + list(legacy.get("_planner_ids", []))))
            dst["aliases"] = list(dict.fromkeys(list(dst.get("aliases", [])) + list(legacy.get("aliases", []))))
        to_remove.append(legacy)
    if to_remove:
        planned = [x for x in planned if x not in to_remove]

    return planned
