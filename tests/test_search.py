import pytest

from designations.scraper.client import FIPScraper


def test_referee_search(run_search):
    result = run_search("ARBITRO")
    assert len(result.assignments) == 4
    assert [p.last_name for p in result.missing_people] == ["Ferrari"]


def test_table_official_search(run_search):
    result = run_search("UDC")
    assert sorted((a.person.last_name, a.role) for a in result.assignments) == [
        ("Neri", "24 secondi"), ("Neri", "Cronometrista"), ("Neri", "Segnapunti"),
        ("Verdi", "Cronometrista"), ("Verdi", "Segnapunti"),
    ]
    assert result.incomplete_people == []


def test_period_excludes_other_dates(run_search):
    result = run_search("ARBITRO", "10-01-2027", "10-01-2027")
    assert {a.game.date_text for a in result.assignments} == {"10 gennaio 2027"}


def test_inverted_period_is_rejected(run_search):
    with pytest.raises(ValueError):
        run_search("ARBITRO", "10-01-2027", "09-01-2027")


def test_network_failure_is_reported_not_raised():
    class Broken:
        def get(self, *args, **kwargs):
            raise ConnectionError("offline")

    games, attempt, html = FIPScraper(session=Broken()).fetch_params({}, "test")
    assert games == [] and html == "" and "offline" in attempt.error
