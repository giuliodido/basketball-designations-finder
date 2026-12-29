"""Search orchestration for referees and table officials."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from ..dates import game_in_period, parse_fip_date_text, parse_search_period, period_label
from ..filters.competitions import _person_accepts_planned_competition, competition_display_name, competition_territory, fallback_competition_from_raw, identify_competition, person_accepts_competition, territory_key
from ..filters.names import person_matches_designation
from ..filters.planner import _merge_planner_competitions
from ..models import Assignment, FetchAttempt, Game, Person, SearchResult
from ..parser.games import parse_games_from_html
from ..parser.page import discover_competition_code, discover_fip_select_options, discover_round_params
from .browser import FIPBrowserNavigator
from .client import FIPScraper
from .sources import _competition_candidate_sources
from .validation import _game_belongs_to_requested_comp, _page_context_matches_request, _same_comp_family
from ..text import normalize_text


def _group_rank(person: Person, group_order: dict[str, list[str]]) -> tuple[int, str]:
    arr = group_order.get(person.kind, [])
    try:
        idx = arr.index(person.group)
    except ValueError:
        idx = len(arr)
    return idx, normalize_text(person.group)


def _sort_search_result(assignments: list[Assignment], missing: list[Person], competitions: list[dict], group_order: dict[str, list[str]]) -> None:
    comp_rank = {str(c.get("id")): i for i, c in enumerate(competitions)}
    def date_key(a: Assignment):
        dt = parse_fip_date_text(a.game.date_text)
        return dt or datetime.max
    assignments.sort(key=lambda a: (
        comp_rank.get(a.competition_id, 9999),
        date_key(a),
        a.game.time_text or "99:99",
        *_group_rank(a.person, group_order),
        normalize_text(a.person.last_name), normalize_text(a.person.first_name),
    ))
    missing.sort(key=lambda p: (*_group_rank(p, group_order), normalize_text(p.last_name), normalize_text(p.first_name)))


def _search_referees(
    start_dt: datetime,
    end_dt: datetime,
    people: list[Person],
    competitions: list[dict],
    group_order: dict[str, list[str]],
    timeout_seconds: float,
    request_delay_seconds: float,
    log: Callable[[str, str], None] | None,
    progress: Callable[[int, int, str], None] | None,
    client_factory: Callable[..., FIPScraper] | None = None,
) -> SearchResult:
    active_people = [p for p in people if p.active and p.kind == "ARBITRO"]
    scraper = (client_factory or FIPScraper)(timeout_seconds, min_interval=request_delay_seconds)
    assignments: list[Assignment] = []
    attempts: list[FetchAttempt] = []
    warnings: list[str] = []
    found_person_ids: set[str] = set()
    dedupe: set[tuple] = set()

    def analyze_games(games: list[Game], candidate_people: list[Person], source: str) -> None:
        for game in games:
            comp = identify_competition(game.championship_raw, competitions)
            for person in candidate_people:
                for role in person.allowed_roles:
                    designation = game.officials.get(role, "")
                    if not person_matches_designation(person, designation):
                        continue
                    if comp is None:
                        if not person.all_competitions:
                            if log:
                                log("FILTER", f"{person.display_name} trovato in una nuova categoria FIP non ancora nel catalogo: '{game.championship_raw or '[vuoto]'}'. Sincronizza il catalogo per poterla selezionare.")
                            continue
                        comp_id, comp_name = fallback_competition_from_raw(game.championship_raw)
                        if log:
                            log("DISCOVER", f"Nuova categoria FIP trovata durante ricerca arbitri: {comp_name}. Mostrata perché {person.display_name} usa 'Tutte le categorie FIP'.")
                    else:
                        comp_id, comp_name = comp
                        if not person_accepts_competition(person, comp_id):
                            if log:
                                log("FILTER", f"{person.display_name} trovato in {comp_name}, ma questo campionato è deselezionato per la persona.")
                            continue
                    key = (person.id, role, normalize_text(game.date_text), game.time_text, normalize_text(game.home), normalize_text(game.away))
                    if key in dedupe:
                        continue
                    dedupe.add(key)
                    assignments.append(Assignment(person, role, game, comp_id, comp_name))
                    found_person_ids.add(person.id)
                    if log:
                        log("MATCH", f"{person.display_name} | {role} | {game.date_text} | {game.home} - {game.away} | {comp_name} | {game.field or game.city} | {game.time_text}")

    if log:
        log("INFO", f"Ricerca ARBITRI avviata per {period_label(start_dt, end_dt)}. Arbitri attivi: {len(active_people)}.")
        log("INFO", "Metodo: intervallo DAL/AL FIP per cognome; fallback data singola/solo cognome e filtro locale del periodo.")

    by_surname: dict[str, list[Person]] = {}
    for p in active_people:
        by_surname.setdefault(normalize_text(p.last_name), []).append(p)

    total = len(by_surname)
    for n, people_same_surname in enumerate(by_surname.values(), start=1):
        surname = people_same_surname[0].last_name
        if progress:
            progress(n - 1, max(1, total), f"Cerco arbitro: {surname}...")
        games, these_attempts, these_warnings = scraper.fetch_for_period(surname, start_dt, end_dt, log=log)
        attempts.extend(these_attempts)
        warnings.extend(these_warnings)
        analyze_games(games, people_same_surname, f"arbitro {surname}")
        if progress:
            progress(n, max(1, total), f"Completato: {surname}")

    missing = [p for p in active_people if p.id not in found_person_ids]
    _sort_search_result(assignments, missing, competitions, group_order)
    if log:
        log("INFO", f"Ricerca arbitri conclusa: {len(assignments)} designazione/i, {len(missing)} senza designazione nel periodo selezionato.")
    return SearchResult(assignments, missing, warnings, attempts)


def _search_udc(
    start_dt: datetime,
    end_dt: datetime,
    people: list[Person],
    competitions: list[dict],
    group_order: dict[str, list[str]],
    timeout_seconds: float,
    request_delay_seconds: float,
    log: Callable[[str, str], None] | None,
    progress: Callable[[int, int, str], None] | None,
    client_factory: Callable[..., FIPScraper] | None = None,
) -> SearchResult:
    """Motore UdC v2: discovery FIP verificata, nessuna categoria inventata.

    FIP non offre un filtro per cognome UdC. Il motore deve quindi navigare le
    competizioni e leggere le designazioni. La regola fondamentale è:
    **una gara non viene mai attribuita alla categoria che stavamo cercando senza
    un'evidenza positiva dalla risposta FIP** (championship_raw o contesto pagina).

    In caso di timeout/risposta incoerente la persona non viene dichiarata
    semplicemente "senza designazione": viene marcata come verifica incompleta.
    """
    active_people = [p for p in people if p.active and p.kind == "UDC"]
    if not active_people:
        return SearchResult([], [], ["Nessun Ufficiale di Campo attivo nella lista."], [])

    # Se la ricerca usa le spunte territoriali, un vecchio UDC con
    # all_competitions=True ma SENZA regioni non puo' trascinare nel piano
    # Campania, Friuli, ecc. Per migrazione lo segnaliamo separatamente,
    # chiedendo di aprire la scheda e scegliere un territorio.
    unconfigured_people = [p for p in active_people if not p.territories]
    active_people = [p for p in active_people if p.territories]

    scraper = (client_factory or FIPScraper)(timeout_seconds, min_interval=request_delay_seconds)
    assignments: list[Assignment] = []
    attempts: list[FetchAttempt] = []
    warnings: list[str] = []
    coverage_warnings: list[str] = []
    found_person_ids: set[str] = set()
    incomplete_person_ids: set[str] = set()
    dedupe: set[tuple] = set()
    browser_navigator = None
    for p in unconfigured_people:
        coverage_warnings.append(
            f"{p.display_name}: elenco UDC migrato senza regioni selezionate. "
            "Apri Modifica UDC e seleziona esplicitamente Lombardia, Nazionale "
            "o altre regioni. Nessuna scansione nazionale involontaria è stata eseguita."
        )

    planned_comps = _merge_planner_competitions(competitions)
    comps_to_scan = [
        comp for comp in planned_comps
        if any(_person_accepts_planned_competition(p, comp) for p in active_people)
    ]
    # Chi seleziona regioni/non nazionale cerca tutte le categorie FIP del
    # catalogo, indipendentemente dal vecchio flag globale 'Preferita'.
    comps_to_scan.sort(key=lambda c: (
        0 if c.get("enabled", True) else 1,
        normalize_text(str(c.get("source_region", ""))),
        normalize_text(str(c.get("name", ""))),
    ))

    # Cache per parametri esatti: evita che legacy/dinamico, più persone o più
    # percorsi di fallback scarichino la stessa pagina FIP più volte.
    fetch_cache: dict[tuple[tuple[str, str], ...], tuple[list[Game], FetchAttempt, str]] = {}

    def fetch_cached(params: dict[str, str], strategy: str):
        key = tuple(sorted((str(k), str(v)) for k, v in params.items()))
        if key in fetch_cache:
            games, original_attempt, html = fetch_cache[key]
            # Non duplichiamo l'Attempt nella diagnostica: la cache è voluta.
            return games, original_attempt, html, True
        games, attempt, html = scraper.fetch_params(dict(params), strategy)
        attempts.append(attempt)
        fetch_cache[key] = (games, attempt, html)
        return games, attempt, html, False

    def relevant_people(comp: dict) -> list[Person]:
        return [p for p in active_people if _person_accepts_planned_competition(p, comp)]

    def mark_incomplete(comp: dict, message: str) -> None:
        people_here = relevant_people(comp)
        for p in people_here:
            incomplete_person_ids.add(p.id)
        full = f"{competition_display_name(comp)}: {message}"
        if full not in coverage_warnings:
            coverage_warnings.append(full)
        if log:
            log("COVERAGE", full)

    def add_assignment(person: Person, role: str, game: Game, comp_id: str, comp_name: str) -> None:
        key = (
            person.id, role,
            normalize_text(game.date_text), game.time_text,
            normalize_text(game.home), normalize_text(game.away),
        )
        if key in dedupe:
            return
        dedupe.add(key)
        assignments.append(Assignment(person, role, game, comp_id, comp_name))
        found_person_ids.add(person.id)
        if log:
            log(
                "MATCH",
                f"{person.display_name} | {role} | {game.date_text} | "
                f"{game.home} - {game.away} | {comp_name} | "
                f"{game.field or game.city} | {game.time_text}",
            )

    def analyze_games(
        games: list[Game],
        html: str,
        comp: dict,
        params: dict[str, str],
        source_desc: str,
        *,
        trusted_provenance: bool = False,
    ) -> tuple[int, int, int]:
        """Ritorna (matched, verified_games, rejected_cross_category)."""
        page_verified, page_mismatch, reason, page_ctx = _page_context_matches_request(html, comp, params)
        if page_mismatch and not games:
            if log:
                log("STALE", f"{source_desc}: risposta FIP su altro contesto ({reason}); sorgente ignorata.")
            return 0, 0, 0

        matched = 0
        verified_games = 0
        rejected = 0
        people_here = relevant_people(comp)
        for game in games:
            if not game_in_period(game, start_dt, end_dt):
                continue

            # Nei risultati del form DAL/AL il pannello principale può restare su
            # un'altra categoria: in quel caso il blocco gara (championship_raw) ha
            # priorità assoluta. Per pagine categoria/giornata vale anche il contesto.
            belongs, actual, why = _game_belongs_to_requested_comp(
                game, comp, competitions, (page_verified or trusted_provenance) and not page_mismatch
            )
            if not belongs:
                rejected += 1
                if log:
                    log(
                        "INTEGRITY",
                        f"SCARTATA {game.date_text} {game.home} - {game.away} durante '{source_desc}': {why}.",
                    )
                continue

            verified_games += 1
            if actual is None:
                actual_id, actual_name = str(comp.get("id")), competition_display_name(comp)
            else:
                actual_id, actual_name = actual
                # ``actual`` può usare l'id legacy/dinamico equivalente. Manteniamo
                # il nome contestuale canonico richiesto quando è la stessa famiglia.
                if _same_comp_family(comp, actual_id):
                    actual_id = str(comp.get("id"))
                    actual_name = competition_display_name(comp)

            for person in people_here:
                # Se il blocco gara identifica una categoria diversa (caso futuro),
                # rispettiamo comunque il filtro persona sull'id effettivo.
                # Il filtro territoriale governa tutti i campionati della regione
                # (sia M/F, inclusi nuovi tornei); quello legacy usa gli ID storici.
                if not _person_accepts_planned_competition(person, comp):
                    continue
                for role in person.allowed_roles:
                    designation = game.officials.get(role, "")
                    if person_matches_designation(person, designation):
                        add_assignment(person, role, game, actual_id, actual_name)
                        matched += 1
        return matched, verified_games, rejected

    if log:
        for p in active_people:
            log("SCOPE", f"UDC {p.display_name}: territori={' + '.join(p.territories) if p.territories else 'modalità legacy'}")
        for p in unconfigured_people:
            log("SCOPE", f"UDC {p.display_name}: territori NON configurati (scansione esclusa).")
        log("INFO", f"Ricerca UFFICIALI DI CAMPO v3 avviata per {period_label(start_dt, end_dt)}. UdC configurati: {len(active_people)}.")
        log(
            "INFO",
            "Integrità: ogni risposta FIP viene verificata contro campionato/sesso/fase/girone; "
            "una gara non viene mai etichettata con la categoria richiesta per semplice assunzione.",
        )
        log("INFO", f"Famiglie di campionato pianificate: {len(comps_to_scan)}. Cache HTTP per URL/parametri esatti attiva.")

    all_catalog_territories = {territory_key(competition_territory(c)) for c in planned_comps if str(c.get("catalog_origin", "")) == "FIP"}
    for person in active_people:
        if person.territories and "*" not in person.territories:
            missing_regions = [r for r in person.territories if territory_key(r) not in all_catalog_territories]
            if missing_regions:
                incomplete_person_ids.add(person.id)
                coverage_warnings.append(
                    f"{person.display_name}: territori assenti dal catalogo FIP: {', '.join(missing_regions)}. "
                    "Sincronizzare il catalogo; verifica non conclusiva."
                )
    total = len(comps_to_scan)
    if not total:
        for p in active_people:
            incomplete_person_ids.add(p.id)
        coverage_warnings.append(
            "Nessun campionato trovato per i territori selezionati. Sincronizzare il "
            "catalogo FIP: la mancanza di categorie non e una prova di assenza di designazioni."
        )
    try:
        for n, comp in enumerate(comps_to_scan, start=1):
            cname = competition_display_name(comp)
            if progress:
                progress(n - 1, max(1, total), f"Scansione UdC: {cname}...")

            comp_had_valid_source = False
            comp_had_network_error = False
            sources = _competition_candidate_sources(comp)
            if not sources:
                mark_incomplete(comp, "nessuna sorgente FIP disponibile nel catalogo")
                continue

            for source_key, source_label, source_params in sources:
                code = str(comp.get("fip_code", "") or "").strip()
                if not code:
                    # Solo per record legacy: leggiamo l'indice della sorgente e
                    # risolviamo il codice dall'option reale. Se non esiste, la sorgente
                    # non contiene quella categoria e non è un errore di copertura.
                    idx_games, idx_attempt, idx_html, _ = fetch_cached(
                        source_params, f"indice {source_label}"
                    )
                    del idx_games
                    if idx_attempt.error:
                        comp_had_network_error = True
                        mark_incomplete(comp, f"indice {source_label} non raggiungibile: {idx_attempt.error}")
                        continue
                    code = discover_competition_code(idx_html, comp)
                    if not code:
                        if log:
                            log("STALE", f"{cname} non presente nell'indice {source_label}; sorgente saltata.")
                        continue

                base = dict(source_params)
                comp_field = str(comp.get("fip_field", "codice_campionato") or "codice_campionato")
                base[comp_field] = code

                base_strategy = f"UdC {cname} | {source_label} | categoria"
                base_games, base_attempt, base_html, _ = fetch_cached(base, base_strategy)
                if base_attempt.error:
                    comp_had_network_error = True
                    mark_incomplete(comp, f"{source_label}: pagina categoria non raggiungibile ({base_attempt.error})")
                    continue

                base_verified, base_mismatch, mismatch_reason, _ctx = _page_context_matches_request(base_html, comp, base)
                # Se il server ha esplicitamente aperto un altro campionato, il catalogo
                # della sorgente è stale/non applicabile: non analizziamo quelle gare.
                if base_mismatch:
                    if log:
                        log("STALE", f"{cname} | {source_label}: {mismatch_reason}. Avvio recupero navigazione reale.")
                    # FIP potrebbe richiedere la coppia codice_ar/campionato vista nei
                    # propri URL di giornata. Prima proviamo un singolo GET canonico;
                    # la risposta deve essere validata, NON basta HTTP 200.
                    canonical = dict(base)
                    canonical.setdefault("codice_ar", "1")
                    retry_games, retry_attempt, retry_html, _ = fetch_cached(
                        canonical, f"UdC {cname} | {source_label} | categoria/codice_ar"
                    )
                    rv, rm, _, _ = _page_context_matches_request(retry_html, comp, canonical)
                    if not retry_attempt.error and not rm and (rv or discover_round_params(retry_html, code)):
                        base, base_games, base_html, base_verified = canonical, retry_games, retry_html, rv
                        base_mismatch = False
                        if log:
                            log("RECOVER", f"{cname} | {source_label}: apertura con codice_ar=1 confermata dal portale.")
                    else:
                        # La navigazione interattiva replica il cambio del menu
                        # Campionato -> Fase -> Girone (Selenium e Chrome locali).
                        # Senza Chromium/driver o senza un cambio confermato la verifica
                        # resta INCOMPLETA, mai "nessuna designazione".
                        try:
                            # I test con adapter mock:// non devono avviare Chrome:
                            # la simulazione non rappresenta un sito navigabile.
                            if str(base_attempt.url).startswith('mock://'):
                                raise RuntimeError('Sorgente simulata: recupero browser non applicabile')
                            if browser_navigator is None:
                                from .browser import FIPBrowserNavigator
                                browser_navigator = FIPBrowserNavigator(timeout_seconds, limiter=scraper.limiter)
                            recovered_pages = browser_navigator.navigate_competition(source_params, code)
                        except Exception as exc:
                            recovered_pages = []
                            if log:
                                log("BROWSER", f"{cname} | {source_label}: navigazione non riuscita: {type(exc).__name__}: {exc}")
                        if recovered_pages:
                            verified_pages = 0
                            for browser_page in recovered_pages:
                                bp = browser_page.params
                                bh = browser_page.html
                                bv, bm, br, _ = _page_context_matches_request(bh, comp, bp)
                                seed = discover_round_params(bh, code)
                                if bm or not (bv or seed):
                                    if log:
                                        log("INTEGRITY", f"{cname}/{browser_page.label}: browser non verificato ({br}); ignorato.")
                                    continue
                                verified_pages += 1
                                comp_had_valid_source = True
                                if log:
                                    log("RECOVER", f"{cname} | {source_label} | {browser_page.label}: pagina {code} confermata.")
                                analyze_games(
                                    parse_games_from_html(bh), bh, comp, bp,
                                    f"{cname}/{source_label}/{browser_page.label}", trusted_provenance=bool(bv or seed),
                                )
                                # Tutte le giornate dalla pagina della specifica
                                # categoria, mai da Serie C o dal form globale.
                                for round_query in seed:
                                    rp = dict(bp); rp.update(round_query)
                                    rgames, ratt, rhtml, _ = fetch_cached(
                                        rp, f"UdC {cname} | {source_label} | {browser_page.label} | giornata {round_query.get('giornata')}"
                                    )
                                    if ratt.error:
                                        comp_had_network_error = True
                                        mark_incomplete(comp, f"{source_label} / {browser_page.label}: {ratt.error}")
                                        continue
                                    analyze_games(
                                        rgames, rhtml, comp, rp,
                                        f"{cname}/{source_label}/{browser_page.label}/giornata",
                                        trusted_provenance=bool(bv or seed),
                                    )
                            if verified_pages:
                                continue
                        mark_incomplete(
                            comp, f"{source_label}: il portale ha mostrato un campionato diverso "
                            f"({mismatch_reason}); cambio menu FIP non confermato"
                        )
                        continue

                # Anche senza selected=..., i link giornata col codice corretto sono
                # un'evidenza positiva. Se non c'è alcuna evidenza e neppure il codice
                # compare nei round link, manteniamo il contesto come non verificato.
                round_seed = discover_round_params(base_html, code)
                if base_verified or round_seed:
                    comp_had_valid_source = True

                # Costruiamo contesti solo dalla pagina della categoria richiesta.
                # Mai combinazioni cartesiane inventate tra fasi/gironi di altre pagine.
                contexts: list[tuple[dict[str, str], str, str, list[Game], bool]] = []
                seen_contexts: set[tuple[tuple[str, str], ...]] = set()

                def add_context(params_ctx: dict[str, str], label_ctx: str, html_ctx: str = "", games_ctx: list[Game] | None = None, trusted: bool = False):
                    key = tuple(sorted((str(k), str(v)) for k, v in params_ctx.items()))
                    if key in seen_contexts:
                        return
                    seen_contexts.add(key)
                    contexts.append((dict(params_ctx), label_ctx, html_ctx, list(games_ctx or []), trusted))

                add_context(base, "categoria", base_html, base_games, bool(base_verified or round_seed))

                phase_options = discover_fip_select_options(base_html, "codice_fase")
                if phase_options:
                    for phase_value, phase_label in phase_options:
                        pp = dict(base); pp["codice_fase"] = phase_value
                        pgames, patt, phtml, _ = fetch_cached(pp, f"UdC {cname} | {source_label} | fase {phase_label}")
                        if patt.error:
                            comp_had_network_error = True
                            mark_incomplete(comp, f"{source_label} / fase {phase_label}: {patt.error}")
                            continue
                        pv, pm, pr, _ = _page_context_matches_request(phtml, comp, pp)
                        if pm:
                            if log:
                                log("INTEGRITY", f"{cname} | {source_label} / fase {phase_label}: risposta incoerente ({pr}), saltata.")
                            continue
                        groups = discover_fip_select_options(phtml, "codice_girone")
                        if groups:
                            for group_value, group_label in groups:
                                gp = dict(pp); gp["codice_girone"] = group_value
                                # La pagina del girone verrà scaricata una sola volta più sotto.
                                add_context(gp, f"fase {phase_label} / girone {group_label}", "", [], bool(pv))
                        else:
                            add_context(pp, f"fase {phase_label}", phtml, pgames, bool(pv))
                else:
                    groups = discover_fip_select_options(base_html, "codice_girone")
                    for group_value, group_label in groups:
                        gp = dict(base); gp["codice_girone"] = group_value
                        add_context(gp, f"girone {group_label}", "", [], bool(base_verified))

                for context_params, context_label, context_html, context_games, trusted_ctx in contexts:
                    # Se non abbiamo già HTML per questo contesto, apriamolo e validiamolo.
                    if not context_html:
                        cg, ca, ch, _ = fetch_cached(
                            context_params,
                            f"UdC {cname} | {source_label} | {context_label} | pagina",
                        )
                        if ca.error:
                            comp_had_network_error = True
                            mark_incomplete(comp, f"{source_label} / {context_label}: pagina non raggiungibile ({ca.error})")
                            continue
                        cv, cm, cr, _ = _page_context_matches_request(ch, comp, context_params)
                        if cm:
                            if log:
                                log("INTEGRITY", f"{cname} | {source_label} / {context_label}: risposta su altro contesto ({cr}), saltata.")
                            continue
                        context_html, context_games = ch, cg
                        trusted_ctx = trusted_ctx or cv or bool(discover_round_params(ch, code))
                        if trusted_ctx:
                            comp_had_valid_source = True

                    # 1) DAL/AL. I singoli blocchi gara vengono verificati per categoria.
                    range_params = dict(context_params)
                    range_params.update(FIPScraper._search_fields(
                        "", "", start_dt.strftime("%d/%m/%Y"), end_dt.strftime("%d/%m/%Y")
                    ))
                    rg, ra, rh, _ = fetch_cached(
                        range_params,
                        f"UdC {cname} | {source_label} | {context_label} | DAL/AL",
                    )
                    if ra.error:
                        comp_had_network_error = True
                        mark_incomplete(comp, f"{source_label} / {context_label} / DAL-AL: {ra.error}")
                        rg, rh = [], ""
                    matched_r, verified_r, rejected_r = analyze_games(
                        rg, rh, comp, range_params,
                        f"{cname}/{source_label}/{context_label}/DAL-AL",
                        trusted_provenance=False,
                    )
                    del matched_r

                    # 2) Pagina corrente: utile se il filtro DAL/AL viene ignorato.
                    analyze_games(
                        context_games, context_html, comp, context_params,
                        f"{cname}/{source_label}/{context_label}/pagina",
                        trusted_provenance=trusted_ctx,
                    )

                    # 3) Giornate reali scoperte dai link della pagina del contesto.
                    rounds = discover_round_params(context_html, code)
                    for ridx, round_query in enumerate(rounds, start=1):
                        rp = dict(context_params); rp.update(round_query)
                        rgames, ratt, rhtml, _ = fetch_cached(
                            rp,
                            f"UdC {cname} | {source_label} | {context_label} | giornata {round_query.get('giornata', ridx)}",
                        )
                        if ratt.error:
                            comp_had_network_error = True
                            mark_incomplete(comp, f"{source_label} / {context_label} / giornata {round_query.get('giornata', ridx)}: {ratt.error}")
                            continue
                        # Il round URL è stato estratto dalla pagina del contesto e porta
                        # lo stesso codice campionato: provenienza attendibile, ma i blocchi
                        # con championship_raw diverso vengono comunque scartati.
                        analyze_games(
                            rgames, rhtml, comp, rp,
                            f"{cname}/{source_label}/{context_label}/giornata",
                            trusted_provenance=trusted_ctx or bool(round_query.get("codice_campionato")),
                        )



            # Se nessuna sorgente del catalogo ha potuto essere validata, non è lecito
            # concludere "nessuna designazione" per le persone interessate.
            if not comp_had_valid_source and comp_had_network_error:
                mark_incomplete(comp, "nessuna sorgente della categoria è stata verificata con successo")
            elif not comp_had_valid_source:
                mark_incomplete(comp, "nessuna sorgente ha confermato il contesto della categoria; risultati non conclusivi")

            if progress:
                progress(n, max(1, total), f"Completato: {cname}")
    finally:
        if browser_navigator is not None:
            try:
                browser_navigator.close()
            except Exception as exc:
                coverage_warnings.append(f"Chiusura browser FIP: {type(exc).__name__}: {exc}")

    # Una persona trovata può avere copertura incompleta: resta nei risultati e viene segnalata.
    incomplete = [p for p in active_people if p.id in incomplete_person_ids] + unconfigured_people
    missing = [
        p for p in active_people
        if p.id not in found_person_ids and p.id not in incomplete_person_ids
    ]
    _sort_search_result(assignments, missing, competitions, group_order)
    incomplete.sort(key=lambda p: (*_group_rank(p, group_order), normalize_text(p.last_name), normalize_text(p.first_name)))

    if log:
        log(
            "INFO",
            f"Ricerca UdC conclusa: {len(assignments)} designazione/i; "
            f"{len(missing)} senza designazione verificata; {len(incomplete)} con verifica incompleta.",
        )
    warnings.extend(coverage_warnings)
    return SearchResult(assignments, missing, warnings, attempts, incomplete, coverage_warnings)

def search_assignments(
    start_date_str: str,
    people: list[Person],
    competitions: list[dict],
    group_order: dict[str, list[str]],
    timeout_seconds: float = 20,
    request_delay_seconds: float = 0.2,
    log: Callable[[str, str], None] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    person_kind: str = "ARBITRO",
    end_date_str: str | None = None,
    client_factory: Callable[..., FIPScraper] | None = None,
) -> SearchResult:
    """Ricerca separata per ARBITRO o UDC su una data o su un intervallo inclusivo."""
    start_dt, end_dt = parse_search_period(start_date_str, end_date_str)
    kind = str(person_kind or "ARBITRO").upper()
    if kind == "UDC":
        return _search_udc(
            start_dt, end_dt, people, competitions, group_order,
            timeout_seconds, request_delay_seconds, log, progress, client_factory,
        )
    return _search_referees(
        start_dt, end_dt, people, competitions, group_order,
        timeout_seconds, request_delay_seconds, log, progress, client_factory,
    )
