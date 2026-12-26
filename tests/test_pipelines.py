"""These run against a real MongoDB server and are skipped if none is up."""
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from hygiene import pipelines
from hygiene.config import MONGO_URI
from hygiene.ingest import load

FIXTURE = Path(__file__).parent / "fixtures" / "FHRS999en-GB.json"


@pytest.fixture(scope="module")
def col():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.skip("no MongoDB server reachable")
    db = client["food_hygiene_test"]
    db.drop_collection("establishments")
    yield db["establishments"]
    client.drop_database("food_hygiene_test")


def run(col, pipeline):
    return list(col.aggregate(pipeline))


def test_load_is_idempotent(col):
    first = load(col, [FIXTURE])
    assert first["inserted"] == 8 and first["documents_in_collection"] == 8
    second = load(col, [FIXTURE])
    assert second["inserted"] == 0 and second["unchanged"] == 8 and second["documents_in_collection"] == 8


def test_indexes_exist(col):
    load(col, [FIXTURE])
    kinds = {tuple(v["key"]) for v in col.index_information().values()}
    assert (("location", "2dsphere"),) in kinds
    assert (("authority.name", 1), ("business_type", 1)) in kinds


def test_rating_distribution_accounts_for_every_document(col):
    load(col, [FIXTURE])
    rows = {r["rating"]: r for r in run(col, pipelines.rating_distribution())}
    assert sum(r["establishments"] for r in rows.values()) == 8
    assert rows["5"]["establishments"] == 3
    assert rows["AwaitingInspection"]["establishments"] == 1
    assert rows["Exempt"]["establishments"] == 1
    assert abs(sum(r["share_pct"] for r in rows.values()) - 100) < 0.5


def test_by_borough_counts_only_rated_eating_out_businesses(col):
    load(col, [FIXTURE])
    rows = {r["borough"]: r for r in run(col, pipelines.by_borough())}
    # Northside: one cafe rated 5 and one takeaway rated 1.
    assert rows["Northside"]["rated"] == 2
    assert rows["Northside"]["rated_0_to_2"] == 1
    assert rows["Northside"]["rated_0_to_2_pct"] == 50.0
    assert rows["Northside"]["rated_5_pct"] == 50.0
    # Southside: pub rated 2 and restaurant rated 4. The school, the mobile
    # caterer, the unrated cafe and the exempt childminder are left out.
    assert rows["Southside"]["rated"] == 2
    assert rows["Southside"]["mean_rating"] == 3.0


def test_by_borough_can_be_limited_to_recent_ratings(col):
    load(col, [FIXTURE])
    rows = {r["borough"]: r for r in run(col, pipelines.by_borough(rated_since=datetime(2025, 1, 1, tzinfo=UTC)))}
    assert rows["Southside"]["rated"] == 1  # the pub was rated in 2022


def test_worst_component_counts_ties_under_each(col):
    load(col, [FIXTURE])
    row = run(col, pipelines.worst_component())[0]
    # Takeaway (10, 10, 20): management. Pub (15, 10, 10): hygiene.
    assert row == {"establishments": 2, "hygiene": 1, "structural": 0, "management": 1}


def test_inspection_age(col):
    load(col, [FIXTURE])
    as_of = datetime(2026, 12, 1, tzinfo=UTC)
    rows = {r["borough"]: r for r in run(col, pipelines.inspection_age_by_borough(as_of))}
    assert rows["Southside"]["over_3_years_pct"] == 50.0  # the pub, rated January 2022
    assert rows["Northside"]["over_3_years_pct"] == 0.0


def test_awaiting_inspection_share(col):
    load(col, [FIXTURE])
    rows = {r["borough"]: r for r in run(col, pipelines.awaiting_inspection_by_borough())}
    assert rows["Southside"]["awaiting_inspection"] == 1
    assert rows["Southside"]["establishments"] == 5  # exempt childminder not counted
    assert rows["Southside"]["awaiting_pct"] == 20.0


def test_geo_query_finds_only_places_within_range(col):
    load(col, [FIXTURE])
    near = run(col, pipelines.near(-0.1281, 51.5080, 200))[0]
    assert near["rated"] == 2 and near["rated_0_to_2"] == 1  # the two Northside businesses
    assert near["furthest_m"] < 200
    assert run(col, pipelines.near(-0.1281, 51.5080, 200, business_types=["Mobile caterer"])) == []
    wide = run(col, pipelines.near(-0.1281, 51.5080, 10_000))[0]
    assert wide["rated"] == 4


def test_postcode_districts_respect_minimum_size(col):
    load(col, [FIXTURE])
    assert run(col, pipelines.postcode_districts(min_rated=150)) == []
    rows = {r["postcode_district"]: r for r in run(col, pipelines.postcode_districts(min_rated=2))}
    assert set(rows) == {"WC2N", "E1"}
