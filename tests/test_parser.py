from designations.models import ALL_ROLES
from designations.parser.games import parse_games_from_html
from designations.parser.page import discover_round_params, extract_fip_page_context


def test_parses_games_from_sample_page(sample_html):
    games = parse_games_from_html(sample_html)
    assert [(g.date_text, g.time_text) for g in games] == [("9 gennaio 2027", "18:00"), ("10 gennaio 2027", "20:30")]
    first = games[0]
    assert (first.home, first.away) == ("Basket Borgofinto", "Pallacanestro Vallechiara")
    assert (first.city, first.province) == ("BORGOFINTO", "XX")
    assert first.officials["1° Arbitro"] == "ROSSI MARIO di BORGOFINTO (XX)"
    assert first.officials["Cronometrista"] == "NERI PAOLO di PRATOLUNGO (XX)"
    assert set(first.officials) >= set(ALL_ROLES)
    assert first.officials["3° Arbitro"] == ""


def test_unrecognised_markup_yields_no_games():
    assert parse_games_from_html("<html><body><p>Manutenzione</p></body></html>") == []
    assert parse_games_from_html("") == []


def test_scraped_fields_are_bounded_and_cleaned(sample_html):
    games = parse_games_from_html(sample_html.replace("Basket Borgofinto", "A\x07" + "x" * 1000))
    assert len(games[0].home) <= 300 and "\x07" not in games[0].home


def test_page_context_reads_selected_competition(sample_html):
    assert extract_fip_page_context(sample_html).competition_code == "DEMO-C"


def test_round_links_keep_region_parameter():
    html = '<a href="?sesso=M&regione_codice=LO&codice_campionato=X&giornata=2">2</a>'
    assert discover_round_params(html, "X") == [
        {"sesso": "M", "regione_codice": "LO", "codice_campionato": "X", "giornata": "2"}
    ]
    assert discover_round_params(html, "OTHER") == []
