"""Download the FSA open data files and load them into MongoDB.

Each establishment becomes one document keyed on its FHRS id, written with
an upsert, so the load can be run again at any time: existing documents are
updated in place and nothing is duplicated.
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from pymongo import ASCENDING, GEOSPHERE, MongoClient, UpdateOne
from pymongo.collection import Collection

from hygiene.config import COLLECTION, DATABASE, FILE_URL, LONDON_AUTHORITY_CODES, MONGO_URI

NUMERIC_RATINGS = {"0", "1", "2", "3", "4", "5"}


def download(dest: Path, codes=LONDON_AUTHORITY_CODES) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    for code in codes:
        target = dest / f"FHRS{code}en-GB.json"
        if not target.exists():
            print(f"downloading authority {code}")
            urllib.request.urlretrieve(FILE_URL.format(code=code), target)
        files.append(target)
    return files


def parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=UTC)


def to_document(raw: dict, extract_date: str) -> dict:
    """Reshape one FSA record into the document that is stored.

    Numbers and dates arrive as text and are given real types so they can be
    compared and averaged. The rating is split in two: `rating` is the 0 to 5
    number or null, and `rating_status` says why there is no number.
    """
    value = raw.get("RatingValue")
    scores = raw.get("Scores") or {}
    geo = raw.get("Geocode") or {}
    address = [raw.get(f"AddressLine{i}") for i in range(1, 5)]
    postcode = (raw.get("PostCode") or "").strip().upper() or None

    doc = {
        "_id": raw["FHRSID"],
        "name": raw.get("BusinessName"),
        "business_type": raw.get("BusinessType"),
        "authority": {"code": int(raw["LocalAuthorityCode"]), "name": raw.get("LocalAuthorityName")},
        "address": [line for line in address if line],
        "postcode": postcode,
        "postcode_district": postcode.split(" ")[0] if postcode and " " in postcode else None,
        "rating": int(value) if value in NUMERIC_RATINGS else None,
        "rating_status": "Rated" if value in NUMERIC_RATINGS else value,
        "rating_date": parse_date(raw.get("RatingDate")),
        # Lower is better for all three. They are only published with a rating.
        "scores": {
            "hygiene": scores.get("Hygiene"),
            "structural": scores.get("Structural"),
            "management": scores.get("ConfidenceInManagement"),
        } if scores.get("Hygiene") is not None else None,
        "new_rating_pending": bool(raw.get("NewRatingPending")),
        "extract_date": parse_date(extract_date),
    }
    try:
        lon, lat = float(geo["Longitude"]), float(geo["Latitude"])
        doc["location"] = {"type": "Point", "coordinates": [lon, lat]}  # GeoJSON order: longitude first
    except (KeyError, TypeError, ValueError):
        pass  # no location published (mobile caterers, home businesses)
    return doc


def read_file(path: Path) -> list[dict]:
    body = json.loads(path.read_text(encoding="utf-8"))["FHRSEstablishment"]
    extract_date = body["Header"]["ExtractDate"]
    return [to_document(raw, extract_date) for raw in body["EstablishmentCollection"]]


def ensure_indexes(col: Collection) -> None:
    col.create_index([("authority.name", ASCENDING), ("business_type", ASCENDING)])
    col.create_index([("rating", ASCENDING)])
    col.create_index([("postcode_district", ASCENDING)])
    col.create_index([("location", GEOSPHERE)], sparse=True)


def load(col: Collection, files: list[Path], batch_size: int = 2000) -> dict:
    ensure_indexes(col)
    totals = {"files": 0, "read": 0, "inserted": 0, "updated": 0, "unchanged": 0}
    for path in files:
        docs = read_file(path)
        totals["files"] += 1
        totals["read"] += len(docs)
        for i in range(0, len(docs), batch_size):
            ops = [UpdateOne({"_id": d["_id"]}, {"$set": d}, upsert=True) for d in docs[i : i + batch_size]]
            result = col.bulk_write(ops, ordered=False)
            totals["inserted"] += result.upserted_count
            totals["updated"] += result.modified_count
            totals["unchanged"] += result.matched_count - result.modified_count
    totals["documents_in_collection"] = col.estimated_document_count()
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path("data/raw"))
    parser.add_argument("--no-download", action="store_true", help="load whatever JSON files are already in --raw")
    args = parser.parse_args()
    paths = sorted(args.raw.glob("FHRS*.json")) if args.no_download else download(args.raw)
    collection = MongoClient(MONGO_URI)[DATABASE][COLLECTION]
    print(json.dumps(load(collection, paths), indent=2))
