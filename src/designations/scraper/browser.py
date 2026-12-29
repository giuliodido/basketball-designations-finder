"""Selenium fallback for cascading menus that ignore plain GET parameters."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode, urlparse, parse_qs
from bs4 import BeautifulSoup

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .http import USER_AGENT, RateLimiter
from ..parser.page import _safe_round_href_candidates, discover_fip_select_options, extract_fip_page_context
from .client import FIP_RESULTS_URL
from ..text import normalize_text


@dataclass
class BrowserPage:
    """Parameters and HTML of a page reached with the browser."""
    params: dict[str, str]
    html: str
    label: str


def pick_navigation_select(html: str, field: str, target: str) -> int:
    """Indice del *vero* select risultati contenente l'opzione, -1 se assente.

    I controlli del form 'Cerca una gara' NON valgono: spesso contengono
    codici campionato di tutte le regioni e causavano falsi discovery.
    """
    soup = BeautifulSoup(html or '', 'html.parser')
    concept = {'codice_campionato': 'campionat', 'codice_fase': 'fase',
               'codice_girone': 'giron', 'sesso': 'sesso',
               'comitato_codice': 'comitato'}.get(field, field)
    choices = []
    for i, sel in enumerate(soup.find_all('select')):
        if sel.find_parent('form'):
            names = {n.get('name', '') for n in sel.find_parent('form').find_all(['input','select'])}
            if {'data_da','data_a','cognome_arbitro','numero_gara'} & names:
                continue
        meta = normalize_text(' '.join([str(sel.get('name','')),str(sel.get('id','')),' '.join(sel.get('class',[]))]))
        has_target = any(str(opt.get('value', '')).strip() == target for opt in sel.find_all('option'))
        if not has_target:
            continue
        score = 10 if concept in meta else 0
        if field == 'codice_campionato' and 'campionat' in meta:
            score += 100
        if score:
            choices.append((score, -i, i))
    return max(choices)[2] if choices else -1


class FIPBrowserNavigator:
    """Driver compatibile Windows/macOS/Linux con Chrome installato.

    Usa il browser solo se richiesto dal core per un campionato che FIP ha
    effettivamente reindirizzato alla pagina predefinita. Ogni cambio di select
    aspetta il ricaricamento del DOM e viene verificato contro il codice scelto.
    """
    def __init__(self, timeout: float = 18.0, *, limiter: RateLimiter | None = None):
        self.timeout = max(4.0, float(timeout))
        self.limiter = limiter or RateLimiter(0.5)
        self.driver = None

    def _start(self):
        if self.driver:
            return
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        opts = Options()
        opts.add_argument('--headless=new')
        opts.add_argument('--disable-gpu')
        opts.add_argument('--window-size=1400,1100')
        opts.add_argument('--no-first-run')
        opts.add_argument('--disable-extensions')
        opts.add_argument('--log-level=3')
        opts.add_argument(f'--user-agent={USER_AGENT}')
        self.driver = webdriver.Chrome(options=opts)
        self.driver.set_page_load_timeout(self.timeout + 8)

    def close(self):
        """Quit the browser if it was started."""
        if self.driver is not None:
            try:
                self.driver.quit()
            finally:
                self.driver = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def _selection_applied(self, field: str, value: str) -> bool:
        current = self.driver.page_source
        ctx = extract_fip_page_context(current)
        actual = {'codice_campionato': ctx.competition_code, 'codice_fase': ctx.phase_code,
                  'codice_girone': ctx.group_code, 'sesso': ctx.gender}.get(field, '')
        # The <select> changes before the AJAX game list: round links must agree too.
        if field == 'codice_campionato':
            codes = {v for href in _safe_round_href_candidates(current)
                     for v in parse_qs(urlparse(href).query).get('codice_campionato', []) if v}
            if codes and value not in codes:
                return False
        if actual == value:
            return True
        # The site may omit selected=; read the live DOM property instead.
        live = self.driver.execute_script('''
            return [...document.querySelectorAll('select')].filter(s =>
              (s.name||'').includes(arguments[0]) || (s.id||'').includes(arguments[0])
            ).map(s=>s.value);
        ''', field)
        return value in (live or [])

    def _select(self, field: str, value: str) -> bool:
        if not value:
            return False
        html = self.driver.page_source
        index = pick_navigation_select(html, field, value)
        if index == -1:
            return False
        # La pagina può utilizzare select nativi nascosti sotto un widget grafico;
        # la sequenza input/change simula il suo onchange JS senza click su overlay.
        self.limiter.wait()
        selected = self.driver.execute_script('''
            const el=document.querySelectorAll('select')[arguments[0]];
            if (!el || ![...el.options].some(x=>x.value===arguments[1])) return false;
            if (el.value===arguments[1]) return true;
            el.value=arguments[1];
            el.dispatchEvent(new Event('input',{bubbles:true}));
            el.dispatchEvent(new Event('change',{bubbles:true}));
            return true;
        ''', index, value)
        if not selected:
            return False
        try:
            WebDriverWait(self.driver, self.timeout, poll_frequency=0.25,
                          ignored_exceptions=(WebDriverException,)).until(
                lambda _driver: self._selection_applied(field, value))
        except TimeoutException:
            return False
        return True

    def _snapshot(self, original: dict[str, str], code: str, phase: str = '', group: str = '', label: str = '') -> BrowserPage:
        html = self.driver.page_source
        values = {str(k): str(v[-1]) for k, v in parse_qs(urlparse(self.driver.current_url).query, keep_blank_values=True).items() if v}
        params = dict(original)
        params.update({k: v for k,v in values.items() if k in {
            'group','comitato_codice','regione_codice','sesso','codice_ar','codice_campionato',
            'codice_fase','codice_girone','giornata'}})
        params['codice_campionato'] = code
        if phase:
            params['codice_fase'] = phase
        if group:
            params['codice_girone'] = group
        params.setdefault('codice_ar','1')
        return BrowserPage(params, html, label)

    def navigate_competition(self, source: dict[str, str], code: str) -> list[BrowserPage]:
        """Select a competition through the page menus and return the confirmed page."""
        self._start()
        # La pagina territoriale reale, senza codice, è il punto di partenza corretto.
        initial = {k: v for k, v in source.items() if k in {'group','regione_codice','comitato_codice','sesso'}}
        self.limiter.wait()
        self.driver.get(FIP_RESULTS_URL + '?' + urlencode(initial))
        try:
            WebDriverWait(self.driver, self.timeout).until(
                EC.presence_of_element_located((By.TAG_NAME, 'select')))
        except TimeoutException as exc:
            raise RuntimeError('I menu del portale non sono comparsi entro il timeout') from exc
        gender = str(source.get('sesso','')).upper()
        if gender and extract_fip_page_context(self.driver.page_source).gender not in ('', gender):
            if not self._select('sesso', gender):
                raise RuntimeError(f'Impossibile selezionare sezione {gender} nel browser')
        # Il codice può non essere disponibile in un comitato: non inventiamo la categoria.
        if not self._select('codice_campionato', code):
            raise RuntimeError(f'Il menu Campionato FIP non ha aperto {code} in questa sorgente')
        ctx = extract_fip_page_context(self.driver.page_source)
        if ctx.competition_code and ctx.competition_code != code:
            raise RuntimeError(f'Selezione browser incoerente: richiesto {code}, visibile {ctx.competition_code}')

        results: list[BrowserPage] = []
        seen = set()
        def add(phase='', group='', label=''):
            snap = self._snapshot(source, code, phase, group, label)
            ctx_now = extract_fip_page_context(snap.html)
            if ctx_now.competition_code and ctx_now.competition_code != code:
                return
            key = tuple(sorted(snap.params.items()))
            if key not in seen:
                seen.add(key)
                results.append(snap)

        add(label='browser/campionato')
        phases = discover_fip_select_options(self.driver.page_source, 'codice_fase')
        if not phases:
            phases = [('', 'fase corrente')]
        for phase, phase_label in phases:
            if phase and not self._select('codice_fase', phase):
                continue
            add(phase=phase,label=f'browser/fase {phase_label}')
            groups = discover_fip_select_options(self.driver.page_source, 'codice_girone')
            if not groups:
                groups = [('', 'girone corrente')]
            for group, group_label in groups:
                if group and not self._select('codice_girone', group):
                    continue
                add(phase=phase, group=group, label=f'browser/{phase_label}/{group_label}')
        return results
