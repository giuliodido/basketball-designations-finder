import csv
import json

import pytest

from designations.exporter.files import export_assignments, resolve_output_path, sanitize_filename
from designations.exporter.story import story_text


@pytest.mark.parametrize("raw, expected", [
    ("../../evil.csv", "evil.csv"),
    ("..\\..\\windows\\evil.csv", "evil.csv"),
    ("/etc/passwd", "passwd"),
    ("C:\\temp\\a.json", "a.json"),
    ("a<b>:c.csv", "a_b_c.csv"),
    ("CON.csv", "_CON.csv"),
    ("..", "export"),
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_long_names_are_truncated_keeping_suffix():
    name = sanitize_filename("x" * 500 + ".csv")
    assert len(name) == 120 and name.endswith(".csv")


def test_malicious_name_stays_inside_output_directory(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    assert resolve_output_path(out, "../../evil.csv") == out.resolve() / "evil.csv"
    with pytest.raises(ValueError):
        resolve_output_path(out, "script.bat")


def test_csv_and_json_export(run_search, tmp_path):
    found = run_search("ARBITRO").assignments
    with export_assignments(found, tmp_path / "r.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    data = json.loads(export_assignments(found, tmp_path / "r.json").read_text(encoding="utf-8"))
    assert rows == data["assignments"]
    assert len(rows) == 4 and {r["cognome"] for r in rows} == {"Rossi", "Bianchi"}


def test_csv_formula_injection_is_neutralised(run_search, tmp_path):
    found = run_search("ARBITRO").assignments[:1]
    found[0].game.home = "=HYPERLINK(1)"
    text = export_assignments(found, tmp_path / "r.csv").read_text(encoding="utf-8-sig")
    assert "'=HYPERLINK(1)" in text


def test_story_text(run_search):
    first = run_search("ARBITRO").assignments[0]
    assert story_text(first).splitlines()[1] == "Basket Borgofinto - Pallacanestro Vallechiara"
