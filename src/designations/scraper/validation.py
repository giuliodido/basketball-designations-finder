"""Checks that a response really belongs to the requested competition."""
from __future__ import annotations

import re
from dataclasses import field
from urllib.parse import urlparse, parse_qs

from ..filters.competitions import competition_display_name, competition_territory, identify_competition, territory_key
from ..models import Game
from ..parser.page import FIPPageContext, _safe_round_href_candidates, extract_fip_page_context
from ..text import normalize_text


def _comp_requested_ids(comp: dict) -> set[str]:
    return {str(x) for x in comp.get("_planner_ids", [str(comp.get("id", ""))]) if str(x)}


def _same_comp_family(comp: dict, comp_id: str) -> bool:
    return str(comp_id) in _comp_requested_ids(comp)


def _page_context_matches_request(
    html: str,
    comp: dict,
    params: dict[str, str],
) -> tuple[bool, bool, str, FIPPageContext]:
    """Valida che FIP abbia realmente aperto il contesto richiesto.

    Returns: (verified, mismatch, reason, context)
    - verified=True: abbiamo evidenza positiva del contesto.
    - mismatch=True: FIP mostra esplicitamente un contesto diverso -> risposta da scartare.
    - entrambi False: markup non sufficiente; il singolo blocco gara dovrà fornire
      l'evidenza tramite ``championship_raw``.
    """
    ctx = extract_fip_page_context(html)
    reasons: list[str] = []
    evidence = 0
    competition_confirmed = False

    expected_gender = str(comp.get("source_gender", "") or params.get("sesso", "")).upper()
    if ctx.gender:
        evidence += 1
        if expected_gender in {"M", "F"} and ctx.gender != expected_gender:
            reasons.append(f"sesso atteso {expected_gender}, pagina {ctx.gender}")

    expected_code = str(comp.get("fip_code", "") or params.get(str(comp.get("fip_field", "codice_campionato")), "")).strip()
    if ctx.competition_code:
        evidence += 1
        if expected_code and normalize_text(ctx.competition_code) != normalize_text(expected_code):
            reasons.append(f"campionato atteso {expected_code}, pagina {ctx.competition_code} ({ctx.competition_label})")
        elif expected_code:
            competition_confirmed = True

    # Doppio controllo: il select può cambiare nel DOM prima che l'elenco gare
    # venga sostituito dall'Ajax. I link di giornata devono perciò confermare
    # lo STESSO campionato, anche quando il menu mostra già quello richiesto.
    if expected_code:
        round_codes: set[str] = set()
        for href in _safe_round_href_candidates(html):
            try:
                qs = parse_qs(urlparse(href).query, keep_blank_values=True)
                vals = qs.get("codice_campionato", [])
                if vals:
                    round_codes.add(str(vals[-1]).strip())
            except Exception:
                pass
        if round_codes:
            if any(normalize_text(code) == normalize_text(expected_code) for code in round_codes):
                evidence += 1
                competition_confirmed = True
            else:
                reasons.append(f"campionato atteso {expected_code}, link giornata {', '.join(sorted(round_codes))}")

    for field, actual, label in (
        ("codice_fase", ctx.phase_code, ctx.phase_label),
        ("codice_girone", ctx.group_code, ctx.group_label),
    ):
        expected = str(params.get(field, "")).strip()
        if actual:
            evidence += 1
            if expected and normalize_text(actual) != normalize_text(expected):
                reasons.append(f"{field} atteso {expected}, pagina {actual} ({label})")

    if reasons:
        return False, True, "; ".join(reasons), ctx
    # FIP può lasciare il sesso, la fase o il girone valorizzati mentre mostra
    # il CAMPIONATO PREDEFINITO. Senza prova diretta del codice atteso, il
    # contesto non è mai verificato (nemmeno se il sesso coincide).
    if expected_code and not competition_confirmed:
        return False, False, f"campionato {expected_code} non confermato dalla pagina o dai link giornata", ctx
    return evidence > 0, False, "", ctx


def _raw_game_competition(game: Game, competitions: list[dict]) -> tuple[str, str] | None:
    raw = str(game.championship_raw or "").strip()
    if not raw or re.fullmatch(r"\d{1,8}", raw):
        return None
    return identify_competition(raw, competitions)


def _game_belongs_to_requested_comp(
    game: Game,
    requested_comp: dict,
    competitions: list[dict],
    page_verified: bool,
) -> tuple[bool, tuple[str, str] | None, str]:
    """Attribuisce una gara solo con un'identità affidabile.

    Un'etichetta sintetica come 'Serie C' non identifica *da sola* la regione.
    Quando il contesto FIP e' verificato, il match viene valutato fra i
    campionati del territorio/sesso richiesto. Un riferimento esplicito a un
    altro territorio non puo' pero' essere sovrascritto dal contesto.
    """
    raw = str(game.championship_raw or "").strip()
    requested_name = competition_display_name(requested_comp)
    requested_region = territory_key(competition_territory(requested_comp))
    gender = str(requested_comp.get("source_gender", "") or "").upper()
    actual = _raw_game_competition(game, competitions)

    if raw and page_verified:
        hay = normalize_text(raw)
        explicitly_named_regions = {
            territory_key(region)
            for region in (competition_territory(c) for c in competitions)
            if region and territory_key(region) != "nazionale"
            and re.search(r"(?<![\w])" + re.escape(normalize_text(region)) + r"(?![\w])", hay)
        }
        if explicitly_named_regions and requested_region not in explicitly_named_regions:
            return False, actual, f"gara dichiara un territorio diverso da '{requested_name}'"

        local_competitions = [
            c for c in competitions
            if territory_key(competition_territory(c)) == requested_region
            and (not gender or not c.get("source_gender")
                 or str(c.get("source_gender")).upper() == gender)
        ]
        scoped = _raw_game_competition(game, local_competitions)
        if scoped is not None:
            if _same_comp_family(requested_comp, scoped[0]):
                return True, (str(requested_comp.get("id")), requested_name), ""
            return False, scoped, f"gara appartiene a '{scoped[1]}', non a '{requested_name}'"

    if actual is not None:
        actual_id, actual_name = actual
        if _same_comp_family(requested_comp, actual_id):
            # Senza contesto, un nome duplicato in regioni diverse e' ambiguo.
            if not page_verified:
                possible = {
                    territory_key(competition_territory(c))
                    for c in competitions
                    if _raw_game_competition(game, [c]) is not None
                }
                if len(possible) > 1:
                    return False, actual, "categoria presente in piu' territori e pagina non verificata"
            return True, (str(requested_comp.get("id")), requested_name), ""
        return False, actual, f"gara appartiene a '{actual_name}', non a '{requested_name}'"
    if page_verified:
        return True, (str(requested_comp.get("id")), requested_name), ""
    return False, None, "categoria della gara non verificabile dal blocco ne' dal contesto pagina"
