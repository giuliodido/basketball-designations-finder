"""HTML to Game records."""
from __future__ import annotations

import re
from dataclasses import field
from bs4 import BeautifulSoup

from ..dates import DATE_TEXT_RE, TIME_RE
from ..models import ALL_ROLES, Game, ROLE_ALIASES
from ..text import normalize_text


def extract_city_and_province(field: str) -> tuple[str, str]:
    """Split a venue line into city and province code."""
    cleaned = re.sub(r"\s+", " ", field or "").strip()
    prov = ""
    m = re.search(r"\(\s*([A-Z]{2})\s*\)\s*$", cleaned, re.I)
    if m:
        prov = m.group(1).upper()
        left = cleaned[:m.start()].strip()
    else:
        left = cleaned

    cap_matches = list(re.finditer(r"\b\d{5}\b", left))
    if cap_matches:
        city = left[cap_matches[-1].end():].strip(" ,-;.")
        if city:
            return city.upper(), prov

    if " - " in left:
        city = left.rsplit(" - ", 1)[-1].strip(" ,-;.")
        if city:
            return city.upper(), prov

    # Last uppercase-ish block, but avoid returning the entire address if possible.
    m2 = re.search(r"([A-ZÀ-ÖØ-Ý][A-ZÀ-ÖØ-Ý' .-]{2,})$", left)
    if m2:
        return m2.group(1).strip().upper(), prov
    return "", prov


def canonical_role(token: str) -> str | None:
    """Map a label to its canonical role, or None."""
    nt = normalize_text(token)
    for role, aliases in ROLE_ALIASES.items():
        if any(nt == normalize_text(alias) for alias in aliases):
            return role
    return None


def _next_nonlabel_value(block: list[str], idx: int) -> str:
    for candidate in block[idx + 1: idx + 5]:
        if not candidate:
            continue
        if canonical_role(candidate):
            return ""
        if normalize_text(candidate) in {
            "squadra di casa", "squadra ospite", "campo di gioco", "info", "arbitri"
        }:
            return ""
        return candidate
    return ""


def _value_after_label(block: list[str], label: str) -> str:
    target = normalize_text(label)
    for i, token in enumerate(block):
        if normalize_text(token) == target:
            return _next_nonlabel_value(block, i)
    return ""


def _section_value_after_label(block: list[str], label: str, *, max_tokens: int = 12) -> str:
    """Ricostruisce valori FIP spezzati su più elementi HTML (es. indirizzi)."""
    target = normalize_text(label)
    structural = {
        "squadra di casa", "squadra ospite", "campo di gioco", "info", "arbitri",
        "ufficiali di campo", "osservatore",
    }
    for i, token in enumerate(block):
        if normalize_text(token) != target:
            continue
        parts: list[str] = []
        for candidate in block[i + 1:i + 1 + max_tokens]:
            nt = normalize_text(candidate)
            if not nt:
                continue
            if canonical_role(candidate) or nt in structural:
                break
            if nt.startswith("gara designata") or nt.startswith("gara non ancora") or nt.startswith("risultato"):
                break
            parts.append(candidate.strip())
            # Per gli indirizzi la provincia finale è un ottimo terminatore.
            if re.search(r"\(\s*[A-Z]{2}\s*\)\s*$", " ".join(parts), re.I):
                break
        return re.sub(r"\s+", " ", " ".join(parts)).strip()
    return ""


def _extract_championship(block: list[str], time_index: int | None) -> str:
    if time_index is None:
        return ""
    chunks: list[str] = []
    for token in block[time_index + 1: time_index + 18]:
        nt = normalize_text(token)
        if nt in {"info", "squadra di casa", "squadra ospite", "campo di gioco"}:
            break
        if nt.startswith("gara designata") or nt.startswith("gara non ancora") or nt.startswith("risultato"):
            continue
        if re.fullmatch(r"\d{1,8}", token.strip()):
            chunks.append(token.strip())
            continue
        chunks.append(token.strip())
        if "girone:" in nt or "fase:" in nt:
            break

    if not chunks:
        return ""
    joined = " ".join(chunks)
    # Prefer a meaningful header containing a competition word.
    competition_words = ["serie", "under", "u17", "u19", "divisione", "eccellenza", "promozione", "nazionale"]
    if any(word in normalize_text(joined) for word in competition_words):
        return joined
    return joined


def _extract_official_value(block: list[str], role_index: int, next_role_index: int | None) -> str:
    """Extract an official designation from the whole role section.

    FIP's markup can split the person's name/locality across multiple nested tags and
    can also inject helper/accessibility strings. Looking only at the very next
    stripped string is therefore brittle. We inspect the complete section up to the
    next role label and rebuild the useful text.
    """
    end = next_role_index if next_role_index is not None else min(len(block), role_index + 20)
    segment = block[role_index + 1:end]
    if not segment:
        return ""

    structural = {
        "info", "arbitri", "ufficiali di campo", "squadra di casa", "squadra ospite",
        "campo di gioco", "gara designata: la designazione e visibile",
    }
    useful: list[str] = []
    for token in segment:
        nt = normalize_text(token)
        if not nt or nt in structural:
            continue
        if nt.startswith("gara designata") or nt.startswith("gara non ancora"):
            continue
        # A new structural label means this role has no value.
        if nt in {"squadra di casa", "squadra ospite", "campo di gioco"}:
            break
        useful.append(token.strip())
        # FIP official designations normally end with the province in parentheses.
        joined = " ".join(useful)
        if re.search(r"\(\s*[A-Z]{2}\s*\)\s*$", joined, re.I):
            break
        if normalize_text(joined).startswith("designazione in attesa di conferma"):
            break

    joined = re.sub(r"\s+", " ", " ".join(useful)).strip()
    if not joined:
        return ""
    # Una designazione FIP reale termina normalmente con la provincia (XX),
    # oppure con il testo di attesa. Se l'ultimo ruolo è vuoto, il vecchio parser
    # poteva inglobare i nomi delle squadre della gara successiva (che compaiono
    # prima della data successiva nel markup). Mai restituire testo arbitrario.
    if re.search(r"\(\s*[A-Z]{2}\s*\)\s*$", joined, re.I):
        return joined
    if normalize_text(joined).startswith("designazione in attesa di conferma"):
        return joined
    return ""


def parse_games_from_html(html: str) -> list[Game]:
    """Extract validated games from a results page."""
    soup = BeautifulSoup(html or "", "html.parser")
    strings: list[str] = []
    for raw in soup.stripped_strings:
        # Normally FIP emits separate elements; splitting embedded newlines also makes
        # the parser robust to minified/changed markup and to diagnostic snapshots.
        for piece in re.split(r"[\r\n]+", raw):
            piece = re.sub(r"\s+", " ", piece).strip()
            if piece:
                strings.append(piece)

    date_indexes = [i for i, s in enumerate(strings) if DATE_TEXT_RE.match(s)]
    games: list[Game] = []

    for pos, idx in enumerate(date_indexes):
        next_idx = date_indexes[pos + 1] if pos + 1 < len(date_indexes) else min(len(strings), idx + 220)
        block = strings[idx:next_idx]
        normalized_block = {normalize_text(x) for x in block}
        if not {"squadra di casa", "squadra ospite", "campo di gioco"}.issubset(normalized_block):
            continue

        time_index = None
        time_text = ""
        for j, token in enumerate(block[1:15], start=1):
            if TIME_RE.match(token):
                time_index = j
                time_text = token
                break

        home = _value_after_label(block, "Squadra di casa")
        away = _value_after_label(block, "Squadra ospite")
        field = _section_value_after_label(block, "Campo di gioco", max_tokens=16)
        if not home or not away:
            continue

        officials: dict[str, str] = {role: "" for role in ALL_ROLES}
        role_positions: list[tuple[int, str]] = []
        for i, token in enumerate(block):
            role = canonical_role(token)
            if role:
                role_positions.append((i, role))
        for rp, (i, role) in enumerate(role_positions):
            next_i = role_positions[rp + 1][0] if rp + 1 < len(role_positions) else None
            officials[role] = _extract_official_value(block, i, next_i)

        city, province = extract_city_and_province(field)
        games.append(Game(
            date_text=strings[idx],
            time_text=time_text,
            home=home,
            away=away,
            championship_raw=_extract_championship(block, time_index),
            field=field,
            city=city,
            province=province,
            officials=officials,
            block_text=" | ".join(block),
        ))
    return games
