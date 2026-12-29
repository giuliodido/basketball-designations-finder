"""Matching of a person against a designation string."""
from __future__ import annotations

import re

from ..models import Person
from ..text import normalize_name


def _contains_token_sequence(haystack: str, needle: str) -> bool:
    h = normalize_name(haystack).split()
    n = normalize_name(needle).split()
    if not h or not n or len(n) > len(h):
        return False
    width = len(n)
    return any(h[i:i + width] == n for i in range(len(h) - width + 1))


def _designation_home(designation: str) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", designation or "").strip()
    m = re.search(r"\(\s*([A-Z]{2})\s*\)\s*$", text, re.I)
    province = m.group(1).upper() if m else ""
    before = text[:m.start()].strip() if m else text
    parts = re.split(r"\s+di\s+", before, flags=re.I)
    city = parts[-1].strip(" ,.-").upper() if len(parts) >= 2 else ""
    return city, province


def person_matches_designation(person: Person, designation: str) -> bool:
    """Return True if a designation string refers to this person."""
    if not designation:
        return False
    # Match the full name first; this survives compound surnames such as DE LUCA.
    name_ok = (
        _contains_token_sequence(designation, person.fip_order_name)
        or _contains_token_sequence(designation, person.display_name)
    )
    # Se la lista contiene soltanto l'iniziale del nome (es. "G"), consentiamo
    # comunque il match. Comune/Provincia restano disambiguatori facoltativi: se
    # non vengono inseriti, l'utente accetta l'eventuale ambiguità tra omonimi.
    if not name_ok and len(normalize_name(person.first_name)) == 1:
        tokens = normalize_name(designation).split()
        surname_tokens = normalize_name(person.last_name).split()
        initial = normalize_name(person.first_name)
        for i in range(max(0, len(tokens) - len(surname_tokens))):
            if tokens[i:i+len(surname_tokens)] == surname_tokens:
                j = i + len(surname_tokens)
                if j < len(tokens) and tokens[j].startswith(initial):
                    name_ok = True
                    break
    if not name_ok:
        return False

    # City/province are optional disambiguators. They are useful when lists include
    # officials from all over Italy or homonyms. Existing configurations with blank
    # location continue to work exactly as before.
    _actual_city, actual_province = _designation_home(designation)
    if person.province and normalize_name(actual_province) != normalize_name(person.province):
        return False
    if person.city:
        # Non dividiamo ingenuamente sul termine "di": molti comuni italiani lo
        # contengono (es. SAN GIORGIO DI PIANO). Il comune FIP deve comparire come
        # suffisso della designazione, subito prima dell'eventuale provincia.
        suffix = normalize_name(person.city)
        if actual_province:
            suffix = f"{suffix} {normalize_name(actual_province)}"
        if not normalize_name(designation).endswith(suffix):
            return False
    return True
