"""Text normalisation shared by parser and filters."""
from __future__ import annotations

import re
import unicodedata


def normalize_text(value: str) -> str:
    """Lowercase, strip accents and collapse whitespace."""
    value = (value or "").replace("’", "'").replace("`", "'")
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower()
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalize_name(value: str) -> str:
    """Uppercase a name and drop punctuation for matching."""
    value = normalize_text(value).upper()
    value = re.sub(r"[^A-Z0-9' ]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _alias_to_regex(alias: str) -> re.Pattern[str]:
    alias_n = normalize_text(alias)
    # User-friendly wildcard: * means any text. Everything else is literal.
    parts = [re.escape(p) for p in alias_n.split("*")]
    expr = ".*".join(parts)
    return re.compile(expr, re.I)
