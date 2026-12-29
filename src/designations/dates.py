"""Italian date parsing and search periods."""
from __future__ import annotations

import re
from datetime import datetime

from .text import normalize_text


ITALIAN_MONTHS = {
    1: "Gennaio", 2: "Febbraio", 3: "Marzo", 4: "Aprile", 5: "Maggio", 6: "Giugno",
    7: "Luglio", 8: "Agosto", 9: "Settembre", 10: "Ottobre", 11: "Novembre", 12: "Dicembre",
}
MONTH_NAMES = {v.lower() for v in ITALIAN_MONTHS.values()}
DATE_TEXT_RE = re.compile(r"^\d{1,2}\s+(?:" + "|".join(sorted(MONTH_NAMES)) + r")\s+\d{4}$", re.I)
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")


def parse_input_date(date_str: str) -> datetime:
    """Parse a user date in one of the accepted formats. Raises ValueError."""
    raw = date_str.strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            pass
    raise ValueError("Inserisci la data nel formato GG-MM-AAAA, per esempio 03-10-2026")


def parse_search_period(start_str: str, end_str: str | None = None) -> tuple[datetime, datetime]:
    """Return start and end dates of a search. Raises ValueError if inverted."""
    start = parse_input_date(start_str)
    end = parse_input_date(end_str) if (end_str or "").strip() else start
    if end < start:
        raise ValueError("La data 'Al' non può essere precedente alla data 'Dal'.")
    return start, end


def italian_date_text(dt: datetime) -> str:
    """Format a date as written on the FIP pages."""
    return f"{dt.day} {ITALIAN_MONTHS[dt.month]} {dt.year}"


def parse_fip_date_text(value: str) -> datetime | None:
    """Parse an Italian long date; None if not recognised."""
    text = re.sub(r"\s+", " ", value or "").strip()
    m = re.match(r"^(\d{1,2})\s+([A-Za-zÀ-ÖØ-öø-ÿ]+)\s+(\d{4})$", text, re.I)
    if not m:
        return None
    day = int(m.group(1))
    month_name = normalize_text(m.group(2))
    month = next((num for num, name in ITALIAN_MONTHS.items() if normalize_text(name) == month_name), None)
    if not month:
        return None
    try:
        return datetime(int(m.group(3)), month, day)
    except ValueError:
        return None


def game_in_period(game: "Game", start_dt: datetime, end_dt: datetime) -> bool:
    """Return True if the game date falls within the period."""
    game_dt = parse_fip_date_text(game.date_text)
    return bool(game_dt and start_dt.date() <= game_dt.date() <= end_dt.date())


def period_label(start_dt: datetime, end_dt: datetime) -> str:
    """Format a period for display."""
    if start_dt.date() == end_dt.date():
        return start_dt.strftime("%d-%m-%Y")
    return f"{start_dt.strftime('%d-%m-%Y')} → {end_dt.strftime('%d-%m-%Y')}"
