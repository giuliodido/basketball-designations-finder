"""Candidate source pages for a competition."""
from __future__ import annotations

import hashlib
import re

from ..text import normalize_text


# Sezioni FIP usate per la ricerca degli Ufficiali di Campo.
# Le URL di base sono pubbliche e vengono completate dinamicamente col codice campionato.
FIP_SOURCE_PARAMS = {
    "NATIONAL_M": {"group": "campionati-nazionali-maschili", "sesso": "M", "comitato_codice": "NAZ", "regione_codice": ""},
    "NATIONAL_F": {"group": "campionati-nazionali-femminili", "sesso": "F", "comitato_codice": "NAZ", "regione_codice": ""},
    "LOMBARDIA_M": {"group": "campionati-regionali", "sesso": "M", "comitato_codice": "RLO", "regione_codice": "LO"},
    "LOMBARDIA_F": {"group": "campionati-regionali", "sesso": "F", "comitato_codice": "RLO", "regione_codice": "LO"},
}
FIP_SOURCE_LABELS = {
    "NATIONAL_M": "Nazionali maschili",
    "NATIONAL_F": "Nazionali femminili",
    "LOMBARDIA_M": "Lombardia maschile",
    "LOMBARDIA_F": "Lombardia femminile",
}


def _competition_candidate_scopes(comp: dict) -> list[str]:
    """Compatibilità con configurazioni precedenti."""
    scope = str(comp.get("fip_scope", "AUTO") or "AUTO").upper()
    if scope in FIP_SOURCE_PARAMS:
        return [scope]
    hay = normalize_text(" ".join([str(comp.get("name", ""))] + [str(x) for x in comp.get("aliases", [])]))
    if "femmin" in hay or re.search(r"\bf\b", hay):
        return ["NATIONAL_F", "LOMBARDIA_F", "NATIONAL_M", "LOMBARDIA_M"]
    if any(x in hay for x in ["serie a ", "serie a2", "nazionale", "serie b nazionale"]):
        return ["NATIONAL_M", "LOMBARDIA_M", "NATIONAL_F", "LOMBARDIA_F"]
    return ["LOMBARDIA_M", "NATIONAL_M", "LOMBARDIA_F", "NATIONAL_F"]


def _competition_candidate_sources(comp: dict) -> list[tuple[str, str, dict[str, str]]]:
    """Restituisce tutte le sorgenti reali da interrogare per una competizione.

    Una categoria regionale compare una sola volta nel catalogo, ma può
    contenere più sorgenti FIP (regione base + comitati/delegazioni). Il motore UdC
    le percorre tutte e deduplica le gare, così il catalogo resta pulito senza perdere
    designazioni amministrate da un comitato specifico.
    """
    multi = comp.get("fip_sources")
    out: list[tuple[str, str, dict[str, str]]] = []
    seen: set[tuple[tuple[str, str], ...]] = set()
    if isinstance(multi, list) and multi:
        for src in multi:
            if not isinstance(src, dict):
                continue
            params_raw = src.get("params", {})
            if not isinstance(params_raw, dict) or not params_raw:
                continue
            params = {str(k): str(v) for k, v in params_raw.items()}
            sig = tuple(sorted(params.items()))
            if sig in seen:
                continue
            seen.add(sig)
            key = str(src.get("source_id", "")) or "DYNAMIC:" + hashlib.sha1(repr(sig).encode(), usedforsecurity=False).hexdigest()[:12]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
            label = str(src.get("source_label", "")) or str(comp.get("source_label", "")) or "Sorgente FIP dinamica"
            out.append((key, label, params))
        if out:
            return out

    dynamic = comp.get("fip_params")
    if isinstance(dynamic, dict) and dynamic:
        params = {str(k): str(v) for k, v in dynamic.items()}
        key = str(comp.get("source_id", "")) or "DYNAMIC:" + hashlib.sha1(repr(sorted(params.items())).encode(), usedforsecurity=False).hexdigest()[:12]  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
        label = str(comp.get("source_label", "")) or "Sorgente FIP dinamica"
        return [(key, label, params)]
    for scope in _competition_candidate_scopes(comp):
        if scope in FIP_SOURCE_PARAMS:
            out.append((scope, FIP_SOURCE_LABELS[scope], dict(FIP_SOURCE_PARAMS[scope])))
    return out
