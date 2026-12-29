"""Short text blocks for social media graphics."""
from __future__ import annotations


from ..models import Assignment, Person


def short_person_name(person: Person) -> str:
    """Format a person as initial and surname."""
    initial = f"{person.first_name[:1]}." if person.first_name else ""
    return f"{initial} {person.last_name}".upper().strip()


def story_text(a: Assignment, include_date: bool = False) -> str:
    """Build the short text block used for social media graphics."""
    loc = a.game.city or a.game.field
    loc_time = " • ".join([x for x in [loc, a.game.time_text] if x])
    lines = [f"{short_person_name(a.person)} — {a.role.upper()}"]
    if include_date:
        lines.append(a.game.date_text.upper())
    lines.extend([f"{a.game.home} - {a.game.away}", loc_time])
    return "\n".join(x for x in lines if x).strip()
