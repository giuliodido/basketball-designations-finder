"""Attack-driven tests: hostile server responses, exported cells and file names."""
import csv
import io
import time

import pytest
import requests

from designations.exporter import files
from designations.parser.games import parse_games_from_html
from designations.scraper import http
from designations.scraper.client import FIPScraper


def response(body=b"", status=200, **headers):
    result = requests.Response()
    result.status_code = status
    result.url = "https://fip.it/risultati/"
    result.raw = io.BytesIO(body)
    result.headers.update(headers)
    return result


def test_session_installs_the_response_guard():
    assert http.guard_response in http.build_session().hooks["response"]


def test_oversized_body_is_refused(monkeypatch):
    monkeypatch.setattr(http, "MAX_RESPONSE_BYTES", 10)
    with pytest.raises(http.UnsafeResponse):
        http.guard_response(response(b"x" * 11))


def test_trickling_body_hits_the_deadline(monkeypatch):
    monkeypatch.setattr(http, "MAX_DOWNLOAD_SECONDS", -1.0)
    with pytest.raises(http.UnsafeResponse):
        http.guard_response(response(b"x"))


@pytest.mark.parametrize("target", [
    "http://fip.it/risultati/", "https://evil.test/", "https://fip.it.evil.test/",
    "//169.254.169.254/latest/meta-data", "file:///etc/passwd",
])
def test_redirect_off_site_is_refused(target):
    with pytest.raises(http.UnsafeResponse):
        http.guard_response(response(status=302, location=target))


def test_normal_body_and_same_site_redirect_pass():
    assert http.guard_response(response(b"<html>")).content == b"<html>"
    http.guard_response(response(status=301, location="/risultati/?a=1"))


def test_network_failure_is_reported_not_raised():
    class Hanging:
        def get(self, *args, **kwargs):
            raise requests.Timeout("read timed out")

    games, attempt, _ = FIPScraper(1, session=Hanging()).fetch_params({}, "test")
    assert games == [] and attempt.error.startswith("Timeout")


@pytest.mark.parametrize("payload", [
    "<div>" * 20_000, "<a href='" + "x" * 200_000, "<table><tr><td>" * 5_000, "\x00<<<>>>" * 10_000,
])
def test_malformed_dom_terminates(payload):
    started = time.monotonic()
    try:
        parse_games_from_html(payload)
    except (ValueError, RecursionError):
        pass
    assert time.monotonic() - started < 30


@pytest.mark.parametrize("value", ["=1+1", "  =1+1", "\n=1+1", "\uff1dSUM(A1)", "@cmd"])
def test_formula_cells_are_neutralised(value):
    assert files._neutralize(value) == "'" + value


@pytest.mark.parametrize("name", [
    "../../evil.csv", "..\\..\\evil.csv", "C:\\Windows\\evil.csv", "CON.csv", "a\x00b.csv", "．．／evil.csv",
])
def test_export_stays_inside_the_chosen_directory(tmp_path, name):
    # The directory is picked by the user in a dialog; the file name is the untrusted part.
    target = files.export_assignments([], files.resolve_output_path(tmp_path, name))
    assert target.parent == tmp_path.resolve()
    with target.open(encoding="utf-8-sig", newline="") as handle:
        assert next(csv.reader(handle, delimiter=";")) == files.CSV_COLUMNS
