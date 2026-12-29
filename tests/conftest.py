import pytest

from designations.demo import DemoContext, SAMPLE_DIR, demo_store
from designations.scraper.search import search_assignments


@pytest.fixture
def sample_html():
    return (SAMPLE_DIR / "serie_c.html").read_text(encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return demo_store(tmp_path / "data")


@pytest.fixture
def run_search(store):
    def run(kind, start=None, end=None):
        data = store.load()
        demo = DemoContext()
        return search_assignments(
            start or demo.date_from, store.people_as_objects(data), data["competitions"], data["groups"],
            request_delay_seconds=0, person_kind=kind, end_date_str=end or demo.date_to,
            client_factory=demo.client_factory,
        )
    return run
