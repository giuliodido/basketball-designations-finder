"""HTTP client for the public results page."""
from __future__ import annotations

import requests
from pathlib import Path
from datetime import datetime
from typing import Callable
from urllib.parse import urlencode

from ..dates import game_in_period, period_label
from ..models import FetchAttempt, Game
from ..parser.games import parse_games_from_html
from .http import RateLimiter, ResponseCache, build_session
from ..text import normalize_text


FIP_RESULTS_URL = "https://fip.it/risultati/"


class FIPScraper:
    """Rate-limited HTTP client of the results page."""
    def __init__(self, timeout_seconds: float = 20.0, *, min_interval: float = 0.0,
                 session: requests.Session | None = None, cache: ResponseCache | None = None):
        self.timeout_seconds = timeout_seconds
        self.session = session or build_session()
        self.limiter = RateLimiter(min_interval)
        self.cache = cache

    def close(self) -> None:
        """Close the HTTP session."""
        self.session.close()

    def __enter__(self) -> "FIPScraper":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _download(self, params: dict[str, str], url: str) -> tuple[str, str, int, int]:
        cached = self.cache.get(url) if self.cache else None
        if cached is not None:
            return cached, url, 200, len(cached.encode("utf-8"))
        self.limiter.wait()
        response = self.session.get(FIP_RESULTS_URL, params=params, timeout=self.timeout_seconds)
        response.raise_for_status()
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"
        if self.cache:
            self.cache.put(url, response.text)
        return response.text, response.url or url, response.status_code, len(response.content)

    @staticmethod
    def _search_fields(
        date_value: str = "", surname: str = "",
        date_from: str = "", date_to: str = "",
    ) -> dict[str, str]:
        return {
            "search": "true",
            "data_singola": date_value,
            "data_da": date_from,
            "data_a": date_to,
            "numero_gara": "",
            "codice_societa": "",
            "nome_squadra": "",
            "codice_campo": "",
            "codice_arbitro": "",
            "cognome_arbitro": surname,
        }

    @classmethod
    def _params(cls, surname: str, date_value: str = "", date_from: str = "", date_to: str = "") -> dict[str, str]:
        return cls._search_fields(date_value, surname, date_from, date_to)

    def fetch_params(self, params: dict[str, str], strategy: str) -> tuple[list[Game], FetchAttempt, str]:
        """Download and parse one query; errors are recorded in the attempt."""
        prepared_url = FIP_RESULTS_URL + "?" + urlencode(params)
        try:
            body, url, status, size = self._download(params, prepared_url)
            games = parse_games_from_html(body)
            attempt = FetchAttempt(
                strategy=strategy,
                url=url,
                status_code=status,
                bytes_count=size,
                parsed_games=len(games),
                target_date_games=0,
            )
            return games, attempt, body
        except Exception as exc:
            attempt = FetchAttempt(
                strategy=strategy,
                url=prepared_url,
                status_code=None,
                bytes_count=0,
                parsed_games=0,
                target_date_games=0,
                error=f"{type(exc).__name__}: {exc}",
            )
            return [], attempt, ""

    def fetch(self, surname: str, date_value: str, strategy: str) -> tuple[list[Game], FetchAttempt, str]:
        """Query by surname and date with a named strategy."""
        return self.fetch_params(self._params(surname, date_value), strategy)

    def fetch_for_period(
        self,
        surname: str,
        start_dt: datetime,
        end_dt: datetime,
        log: Callable[[str, str], None] | None = None,
    ) -> tuple[list[Game], list[FetchAttempt], list[str]]:
        """Search a period with fallback query strategies."""
        attempts: list[FetchAttempt] = []
        warnings: list[str] = []
        start_fip = start_dt.strftime("%d/%m/%Y")
        end_fip = end_dt.strftime("%d/%m/%Y")

        strategies: list[tuple[str, dict[str, str]]] = [
            (
                "intervallo DAL/AL + cognome",
                self._params(surname, date_from=start_fip, date_to=end_fip),
            ),
        ]
        if start_dt.date() == end_dt.date():
            strategies.append((
                "data singola + cognome",
                self._params(surname, date_value=start_fip),
            ))
        strategies.append(("solo cognome (fallback)", self._params(surname)))

        seen_game_keys: set[tuple] = set()
        target_games: list[Game] = []

        for idx, (label, params) in enumerate(strategies):
            games, attempt, html = self.fetch_params(params, label)
            filtered = [g for g in games if game_in_period(g, start_dt, end_dt)]
            attempt.target_date_games = len(filtered)
            attempts.append(attempt)

            if log:
                if attempt.error:
                    log("ERROR", f"{surname} | {label}: {attempt.error}")
                else:
                    log(
                        "INFO",
                        f"{surname} | {label} | HTTP {attempt.status_code} | {attempt.bytes_count} byte | "
                        f"gare lette {attempt.parsed_games} | nel periodo {attempt.target_date_games}",
                    )

            for game in filtered:
                key = (
                    normalize_text(game.date_text), game.time_text,
                    normalize_text(game.home), normalize_text(game.away),
                )
                if key not in seen_game_keys:
                    seen_game_keys.add(key)
                    target_games.append(game)

            # The DAL/AL query is the most reliable strategy on FIP and fixes the
            # month-boundary issue observed when data_singola was ignored.
            if target_games and idx == 0:
                break

            if html and not games and "cerca una gara" not in normalize_text(html):
                warnings.append(f"{surname}: risposta FIP ricevuta ma struttura pagina inattesa.")

        if not target_games:
            warnings.append(
                f"{surname}: nessuna gara nel periodo {period_label(start_dt, end_dt)} trovata dopo tutti i tentativi."
            )
        return target_games, attempts, warnings

    # Compatibilità con test/integrazioni delle versioni precedenti.
    def fetch_for_target_date(
        self, surname: str, target_dt: datetime,
        log: Callable[[str, str], None] | None = None,
    ) -> tuple[list[Game], list[FetchAttempt], list[str]]:
        """Search a single day."""
        return self.fetch_for_period(surname, target_dt, target_dt, log=log)


def make_client_factory(cache_ttl_seconds: float = 0.0, cache_dir: Path | None = None):
    """Build the factory used by searches; caching is off unless a positive TTL is given."""
    cache = ResponseCache(cache_dir, cache_ttl_seconds) if cache_dir and cache_ttl_seconds > 0 else None

    def factory(timeout_seconds: float, *, min_interval: float = 0.0) -> FIPScraper:
        return FIPScraper(timeout_seconds, min_interval=min_interval, cache=cache)

    return factory
