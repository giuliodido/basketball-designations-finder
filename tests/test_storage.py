import pytest

from designations.storage.store import DataStore, ListImportError


def test_fresh_installation_contains_no_people(tmp_path):
    assert DataStore(tmp_path).load()["people"] == []


def test_people_list_round_trip(store, tmp_path):
    data = store.load()
    store.export_people_list(data, "ARBITRO", str(tmp_path / "lista"))
    payload = store.read_people_list(str(tmp_path / "lista.gapmblist"), "ARBITRO")
    assert len(payload["people"]) == 3
    assert "email" not in payload["created_with"]


def test_invalid_list_is_rejected(store, tmp_path):
    bad = tmp_path / "bad.gapmblist"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(ListImportError):
        store.read_people_list(str(bad), "ARBITRO")
