"""Page context, round links and select options of the results page."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse, parse_qs
from bs4 import BeautifulSoup

from ..text import _alias_to_regex, normalize_text


def _safe_round_href_candidates(html: str) -> list[str]:
    '''Return round hrefs without HTML entity decoding corrupting FIP query keys.

    FIP query strings contain ``&regione_codice=``. Some HTML parsing paths may
    interpret the prefix ``&reg`` as the HTML entity ``®``; the resulting URL then
    contains ``...maschili®ione_codice=...`` and FIP responds with HTTP 500.
    '''
    raw = html or ""
    hrefs: list[str] = []
    seen: set[str] = set()

    # Read href from raw HTML first. Deliberately do NOT html.unescape() the whole
    # href: only decode explicit ampersand entities so '&regione_codice' stays intact.
    pattern = re.compile(r"href\s*=\s*([\"'])(.*?)\1", re.I | re.S)
    for match in pattern.finditer(raw):
        href = match.group(2).strip()
        if "giornata=" not in href:
            continue
        href = href.replace("&amp;", "&").replace("&#038;", "&").replace("&#38;", "&")
        href = href.replace("®ione_codice=", "&regione_codice=")
        if href not in seen:
            seen.add(href)
            hrefs.append(href)

    if not hrefs:
        soup = BeautifulSoup(raw, "html.parser")
        for a in soup.find_all("a", href=True):
            href = str(a.get("href", "")).strip().replace("®ione_codice=", "&regione_codice=")
            if "giornata=" in href and href not in seen:
                seen.add(href)
                hrefs.append(href)
    return hrefs


def _repair_round_query(params: dict[str, str]) -> dict[str, str]:
    '''Repair the specific FIP/HTML-entity corruption seen in round URLs.'''
    fixed = dict(params)
    group = fixed.get("group", "")
    marker = "®ione_codice="
    if marker in group:
        group_value, region_value = group.split(marker, 1)
        fixed["group"] = group_value
        fixed.setdefault("regione_codice", region_value)
    for bad_key in list(fixed):
        if bad_key.startswith("®ione_codice"):
            fixed.setdefault("regione_codice", fixed.pop(bad_key))
    return fixed


def discover_round_params(html: str, competition_code: str = "") -> list[dict[str, str]]:
    '''Extract FIP round/fase query parameters robustly for UdC scanning.'''
    wanted_code = str(competition_code or "").strip()
    out: list[dict[str, str]] = []
    seen: set[tuple[tuple[str, str], ...]] = set()

    for href in _safe_round_href_candidates(html):
        try:
            qs = parse_qs(urlparse(href).query, keep_blank_values=True)
        except Exception:
            continue
        params = {str(k): str(v[-1]) for k, v in qs.items() if v}
        params = _repair_round_query(params)
        if not params.get("giornata"):
            continue
        code = params.get("codice_campionato", "")
        if wanted_code and code and normalize_text(code) != normalize_text(wanted_code):
            continue
        if not code:
            params["codice_campionato"] = wanted_code

        allowed = {
            "group", "sesso", "comitato_codice", "regione_codice",
            "codice_campionato", "codice_fase", "codice_girone",
            "codice_ar", "giornata",
        }
        params = {k: v for k, v in params.items() if k in allowed}
        key = tuple(sorted(params.items()))
        if key in seen:
            continue
        seen.add(key)
        out.append(params)
    return out

def discover_competition_code(html: str, comp: dict) -> str:
    """Trova il value dell'option FIP del campionato usando nome/alias configurati.

    Il codice non è hardcoded per i campionati regionali: viene letto dalla pagina FIP,
    così un cambio di codice stagione non richiede una modifica del programma.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    aliases = [str(comp.get("name", ""))] + [str(x) for x in comp.get("aliases", [])]
    candidates: list[tuple[int, str]] = []

    for select in soup.find_all("select"):
        select_name = normalize_text(str(select.get("name", "")))
        # In genere è codice_campionato; se FIP rinomina il campo, accettiamo anche
        # select che abbiano campionato nell'id/class.
        select_meta = " ".join([
            select_name,
            normalize_text(str(select.get("id", ""))),
            normalize_text(" ".join(select.get("class", []) if isinstance(select.get("class"), list) else [])),
        ])
        if "campionat" not in select_meta:
            continue

        for option in select.find_all("option"):
            value = str(option.get("value", "")).strip()
            label = re.sub(r"\s+", " ", option.get_text(" ", strip=True)).strip()
            if not value or not label:
                continue
            nlabel = normalize_text(label)
            best = 0
            for alias in aliases:
                if not alias:
                    continue
                na = normalize_text(alias).replace("*", "").strip()
                if nlabel == na:
                    best = max(best, 10_000 + len(na))
                    continue
                try:
                    if _alias_to_regex(alias).search(nlabel):
                        best = max(best, 1_000 + len(na))
                except re.error:
                    pass
            if best:
                candidates.append((best, value))

    if not candidates:
        return ""
    candidates.sort(reverse=True)
    return candidates[0][1]


def discover_fip_select_options(html: str, field_name: str) -> list[tuple[str, str]]:
    """Legge tutte le option di un select FIP (fase/girone/ecc.) senza hardcoding dei valori.

    FIP usa attualmente campi come ``codice_fase`` e ``codice_girone``; se il
    markup cambia ma id/class mantengono il concetto, il fallback sul metadata del
    select continua a riconoscerli.
    """
    wanted = normalize_text(field_name)
    concept = "fase" if "fase" in wanted else ("girone" if "giron" in wanted else wanted)
    soup = BeautifulSoup(html or "", "html.parser")
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for select in soup.find_all("select"):
        classes = select.get("class", [])
        if not isinstance(classes, list):
            classes = [classes]
        meta = normalize_text(" ".join([
            str(select.get("name", "")), str(select.get("id", "")),
            " ".join(str(x) for x in classes),
        ]))
        actual = normalize_text(str(select.get("name", "")))
        if actual != wanted and concept not in meta:
            continue
        for option in select.find_all("option"):
            value = str(option.get("value", "")).strip()
            label = re.sub(r"\s+", " ", option.get_text(" ", strip=True)).strip()
            if not value or not label:
                continue
            nlabel = normalize_text(label)
            if nlabel in {"seleziona", "tutti", "tutte", "fase", "girone"} or nlabel.startswith("seleziona "):
                continue
            if value in seen:
                continue
            seen.add(value)
            out.append((value, label))
        if out:
            break
    return out


@dataclass(frozen=True)
class FIPPageContext:
    """Contesto realmente selezionato nella pagina risultati FIP.

    I campi possono restare vuoti se il markup non espone un'opzione selected.
    In quel caso il motore UdC NON inventa il contesto: usa soltanto evidenze
    presenti nel blocco gara oppure considera la risposta non verificabile.
    """
    gender: str = ""
    competition_code: str = ""
    competition_label: str = ""
    phase_code: str = ""
    phase_label: str = ""
    group_code: str = ""
    group_label: str = ""


def _core_is_search_form_control(tag) -> bool:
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


def _select_metadata(select) -> str:
    classes = select.get("class", [])
    if not isinstance(classes, list):
        classes = [classes]
    return normalize_text(" ".join([
        str(select.get("name", "")), str(select.get("id", "")),
        " ".join(str(x) for x in classes),
    ]))


def _selected_option(select) -> tuple[str, str]:
    """Restituisce value/label dell'opzione realmente selezionata, se esplicita."""
    selected = select.find("option", selected=True)
    if selected is None:
        # Varianti HTML comuni: selected="selected" viene già catturato da BS4;
        # alcuni temi usano aria-selected/data-selected.
        selected = select.find("option", attrs={"aria-selected": "true"})
    if selected is None:
        selected = select.find("option", attrs={"data-selected": "true"})
    if selected is None:
        return "", ""
    value = str(selected.get("value", "")).strip()
    label = re.sub(r"\s+", " ", selected.get_text(" ", strip=True)).strip()
    return value, label


def extract_fip_page_context(html: str) -> FIPPageContext:
    """Legge il contesto *effettivamente mostrato* dal pannello risultati FIP.

    È deliberatamente conservativo: ignora il form globale "Cerca una gara" e
    considera solo select del pannello risultati. Questo evita che una risposta
    fallback venga etichettata con la categoria che avevamo chiesto invece di
    quella che FIP ha realmente restituito.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    values = {
        "gender": "", "competition_code": "", "competition_label": "",
        "phase_code": "", "phase_label": "", "group_code": "", "group_label": "",
    }
    for select in soup.find_all("select"):
        if _core_is_search_form_control(select):
            continue
        meta = _select_metadata(select)
        value, label = _selected_option(select)
        if not value and not label:
            continue
        nlabel = normalize_text(label)
        nvalue = normalize_text(value)
        if ("sesso" in meta or "gender" in meta or "campionati maschili" in nlabel or "campionati femminili" in nlabel):
            if "femmin" in nlabel or nvalue in {"f", "femminile"}:
                values["gender"] = "F"
            elif "maschil" in nlabel or nvalue in {"m", "maschile"}:
                values["gender"] = "M"
            continue
        if "campionat" in meta and not values["competition_code"]:
            values["competition_code"] = value
            values["competition_label"] = label
            continue
        if "fase" in meta and not values["phase_code"]:
            values["phase_code"] = value
            values["phase_label"] = label
            continue
        if "giron" in meta and not values["group_code"]:
            values["group_code"] = value
            values["group_label"] = label
            continue
    return FIPPageContext(**values)
