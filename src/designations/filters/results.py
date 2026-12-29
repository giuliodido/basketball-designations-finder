"""Local free-text filter over results already fetched."""
from __future__ import annotations

from ..models import Assignment
from ..text import normalize_text


def search_blob(a: Assignment) -> str:
    """Normalised text of an assignment, used by the local filter."""
    return normalize_text(" | ".join([
        a.person.kind, a.person.group, a.person.display_name, a.role, a.competition_name,
        a.game.home, a.game.away, a.game.field, a.game.city, a.game.province,
        a.game.time_text, a.game.date_text,
    ]))


def filter_assignments(assignments: list[Assignment], query: str) -> list[Assignment]:
    """Every whitespace-separated term must appear somewhere in the record."""
    terms = normalize_text(query).split()
    return [a for a in assignments if all(t in search_blob(a) for t in terms)]
