import pytest

from designations.filters.competitions import competition_territory, identify_competition, territory_key
from designations.filters.names import person_matches_designation
from designations.filters.results import filter_assignments
from designations.models import Person


def person(first="Mario", last="Rossi", city="", province="", kind="ARBITRO"):
    return Person("p", kind, "G", first, last, True, True, (), city, province)


@pytest.mark.parametrize("who, text, expected", [
    (person(), "ROSSI MARIO di BORGOFINTO (XX)", True),
    (person(), "ROSSINI MARIO di BORGOFINTO (XX)", False),
    (person(first="M"), "ROSSI MARIO di BORGOFINTO (XX)", True),
    (person(last="De Santis"), "DE SANTIS MARIO di BORGOFINTO (XX)", True),
    (person(city="Borgofinto", province="XX"), "ROSSI MARIO di BORGOFINTO (XX)", True),
    (person(city="Altrove"), "ROSSI MARIO di BORGOFINTO (XX)", False),
    (person(), "", False),
])
def test_name_and_location_matching(who, text, expected):
    assert person_matches_designation(who, text) is expected


def test_competition_identification_prefers_region():
    comps = [{"id": c, "name": "Serie C", "aliases": [], "source_region": r}
             for c, r in (("ven", "Veneto"), ("lom", "Lombardia"))]
    assert identify_competition("Serie C Lombardia", comps)[0] == "lom"
    assert identify_competition("Coppa sconosciuta", comps) is None


def test_territory_is_taken_from_the_competition():
    assert competition_territory({"fip_scope": "NATIONAL_M"}) == "NAZIONALE"
    assert competition_territory({"source_region": "Lombardia"}) == "LOMBARDIA"
    assert territory_key("Friuli-Venezia Giulia") == territory_key("friuli venezia giulia")


def test_invalid_person_is_rejected():
    with pytest.raises(ValueError):
        person(kind="ALTRO")
    with pytest.raises(ValueError):
        person(last=" ")


def test_local_filter_requires_every_term(run_search):
    found = run_search("ARBITRO").assignments
    assert len(filter_assignments(found, "")) == len(found) == 4
    assert [a.person.last_name for a in filter_assignments(found, "rossi rivalta")] == ["Rossi"]
    assert filter_assignments(found, "rossi inesistente") == []
