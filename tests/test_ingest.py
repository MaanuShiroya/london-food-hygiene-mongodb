from datetime import UTC, datetime
from pathlib import Path

from hygiene.analysis import wilson
from hygiene.ingest import read_file, to_document

FIXTURE = Path(__file__).parent / "fixtures" / "FHRS999en-GB.json"


def docs():
    return {d["_id"]: d for d in read_file(FIXTURE)}


def test_text_fields_get_real_types():
    d = docs()[1]
    assert d["rating"] == 5 and d["rating_status"] == "Rated"
    assert d["rating_date"] == datetime(2026, 6, 1, tzinfo=UTC)
    assert d["extract_date"] == datetime(2026, 12, 1, tzinfo=UTC)
    assert d["authority"] == {"code": 999, "name": "Northside"}
    assert d["scores"] == {"hygiene": 0, "structural": 5, "management": 0}
    assert d["address"] == ["1 Test Street", "London"]


def test_postcode_is_normalised_and_district_extracted():
    d = docs()[1]
    assert d["postcode"] == "WC2N 5DU"
    assert d["postcode_district"] == "WC2N"
    assert docs()[6]["postcode"] is None and docs()[6]["postcode_district"] is None


def test_location_is_geojson_longitude_first():
    assert docs()[1]["location"] == {"type": "Point", "coordinates": [-0.1281, 51.508]}


def test_missing_or_null_coordinates_leave_location_out():
    assert "location" not in docs()[6]  # Geocode is null
    assert "location" not in docs()[8]  # Geocode has null values


def test_unrated_establishments_keep_their_status():
    assert docs()[5]["rating"] is None and docs()[5]["rating_status"] == "AwaitingInspection"
    assert docs()[5]["scores"] is None and docs()[5]["rating_date"] is None
    assert docs()[8]["rating"] is None and docs()[8]["rating_status"] == "Exempt"


def test_minimal_record_does_not_fail():
    d = to_document({"FHRSID": 99, "LocalAuthorityCode": "501", "RatingValue": "3"}, "2026-01-01")
    assert d["_id"] == 99 and d["rating"] == 3 and d["address"] == [] and d["scores"] is None


def test_wilson_interval():
    low, high = wilson(10, 100)
    assert 5.0 < low < 6.0 and 17.0 < high < 18.0
    assert wilson(0, 0) == (0.0, 0.0)
    assert wilson(0, 50)[0] == 0.0
