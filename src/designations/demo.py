"""Offline demo: an HTTP session stand-in serving the fictional pages in sample_data/."""
from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from .scraper.client import FIPScraper
from .storage.store import DataStore

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"
PAGES = {"DEMO-C": "serie_c.html", "DEMO-U17": "u17_eccellenza.html"}


class DemoResponse:
    """Minimal stand-in for requests.Response."""
    status_code = 200
    encoding = "utf-8"

    def __init__(self, url: str, text: str):
        self.url = url
        self.text = text
        self.content = text.encode("utf-8")

    def raise_for_status(self) -> None:
        """Demo responses always succeed."""
        pass


class DemoSession:
    """Never touches the network. Without a competition code every sample page is returned."""

    def get(self, url: str, params: dict[str, str] | None = None, timeout: float | None = None) -> DemoResponse:
        """Return the sample page matching the requested competition."""
        code = (params or {}).get("codice_campionato", "")
        names = [PAGES[code]] if code in PAGES else list(PAGES.values())
        if code in PAGES:
            body = (SAMPLE_DIR / names[0]).read_text(encoding="utf-8")
        else:
            body = "".join(
                (SAMPLE_DIR / n).read_text(encoding="utf-8").split("</div>", 1)[1] for n in names
            ) + "<p>cerca una gara</p>"
        return DemoResponse(f"demo://results?{urlencode(params or {})}", body)

    def close(self) -> None:
        """Nothing to release."""
        pass


def demo_client_factory(timeout_seconds: float, *, min_interval: float = 0.0) -> FIPScraper:
    """Build a scraper that reads the sample pages."""
    return FIPScraper(timeout_seconds, session=DemoSession())


@dataclass(frozen=True)
class DemoContext:
    """Dates and client factory of the offline demo."""
    date_from: str = "09-01-2027"
    date_to: str = "10-01-2027"
    client_factory: Callable[..., FIPScraper] = demo_client_factory


def demo_store(root: Path | None = None) -> DataStore:
    """A throw-away data directory, so the demo never reads or writes the user's lists."""
    store = DataStore(root or Path(tempfile.mkdtemp(prefix="designations_demo_")))
    store.save(json.loads((SAMPLE_DIR / "demo_config.json").read_text(encoding="utf-8")))
    return store
