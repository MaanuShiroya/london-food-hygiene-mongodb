"""MongoDB aggregation pipelines. Each function returns a pipeline (a list
of stages) so it can be read, tested and run on its own."""
from __future__ import annotations

from datetime import datetime

from hygiene.config import EATING_OUT

RATED = {"rating": {"$ne": None}}


def _share(condition: dict) -> dict:
    """$group accumulator: the fraction of documents where `condition` holds."""
    return {"$avg": {"$cond": [condition, 1, 0]}}


def _pct(field: str) -> dict:
    """$project expression: a fraction from $group as a percentage to 1 dp."""
    return {"$round": [{"$multiply": [100, f"${field}"]}, 1]}


def rating_distribution() -> list[dict]:
    return [
        {"$group": {"_id": {"$ifNull": [{"$toString": "$rating"}, "$rating_status"]}, "establishments": {"$sum": 1}}},
        {"$setWindowFields": {"output": {"total": {"$sum": "$establishments"}}}},
        {"$project": {"_id": 0, "rating": "$_id", "establishments": 1,
                      "share_pct": {"$round": [{"$multiply": [100, {"$divide": ["$establishments", "$total"]}]}, 1]}}},
        {"$sort": {"rating": 1}},
    ]


def by_borough(business_types: list[str] = EATING_OUT, rated_since: datetime | None = None) -> list[dict]:
    """Rated restaurants, takeaways and pubs in each borough.

    A rating of 2 or lower means the inspector found that improvement is
    necessary, so that share is the headline measure. `rated_since` limits
    the comparison to recent inspections.
    """
    match = {**RATED, "business_type": {"$in": business_types}}
    if rated_since:
        match["rating_date"] = {"$gte": rated_since}
    return [
        {"$match": match},
        {"$group": {
            "_id": "$authority.name",
            "rated": {"$sum": 1},
            "rated_5_pct": _share({"$eq": ["$rating", 5]}),
            "rated_0_to_2_pct": _share({"$lte": ["$rating", 2]}),
            "rated_0_to_2": {"$sum": {"$cond": [{"$lte": ["$rating", 2]}, 1, 0]}},
            "mean_rating": {"$avg": "$rating"},
        }},
        {"$project": {"_id": 0, "borough": "$_id", "rated": 1, "rated_5_pct": _pct("rated_5_pct"), "rated_0_to_2_pct": _pct("rated_0_to_2_pct"), "rated_0_to_2": 1,
                      "mean_rating": {"$round": ["$mean_rating", 2]}}},
        {"$sort": {"rated_0_to_2_pct": -1}},
    ]


def by_business_type() -> list[dict]:
    return [
        {"$match": RATED},
        {"$group": {
            "_id": "$business_type",
            "rated": {"$sum": 1},
            "rated_5_pct": _share({"$eq": ["$rating", 5]}),
            "rated_0_to_2_pct": _share({"$lte": ["$rating", 2]}),
            "mean_rating": {"$avg": "$rating"},
        }},
        {"$match": {"rated": {"$gte": 100}}},
        {"$project": {"_id": 0, "business_type": "$_id", "rated": 1, "rated_5_pct": _pct("rated_5_pct"), "rated_0_to_2_pct": _pct("rated_0_to_2_pct"),
                      "mean_rating": {"$round": ["$mean_rating", 2]}}},
        {"$sort": {"rated_0_to_2_pct": -1}},
    ]


def component_scores_by_rating() -> list[dict]:
    """Average of the three inspection scores at each rating (lower is better)."""
    return [
        {"$match": {**RATED, "scores": {"$ne": None}}},
        {"$group": {
            "_id": "$rating",
            "establishments": {"$sum": 1},
            "hygiene": {"$avg": "$scores.hygiene"},
            "structural": {"$avg": "$scores.structural"},
            "management": {"$avg": "$scores.management"},
        }},
        {"$project": {"_id": 0, "rating": "$_id", "establishments": 1,
                      "hygiene": {"$round": ["$hygiene", 1]}, "structural": {"$round": ["$structural", 1]},
                      "management": {"$round": ["$management", 1]}}},
        {"$sort": {"rating": 1}},
    ]


def worst_component() -> list[dict]:
    """For places rated 0 to 2: which of the three scores was the worst one.

    Ties are counted under every component that shares the worst score.
    """
    return [
        {"$match": {"rating": {"$lte": 2}, "scores": {"$ne": None}}},
        {"$set": {"worst": {"$max": ["$scores.hygiene", "$scores.structural", "$scores.management"]}}},
        {"$group": {
            "_id": None,
            "establishments": {"$sum": 1},
            "hygiene": {"$sum": {"$cond": [{"$eq": ["$scores.hygiene", "$worst"]}, 1, 0]}},
            "structural": {"$sum": {"$cond": [{"$eq": ["$scores.structural", "$worst"]}, 1, 0]}},
            "management": {"$sum": {"$cond": [{"$eq": ["$scores.management", "$worst"]}, 1, 0]}},
        }},
        {"$project": {"_id": 0}},
    ]


def inspection_age_by_borough(as_of: datetime, business_types: list[str] = EATING_OUT) -> list[dict]:
    """How long ago each borough's eating-out businesses were last rated."""
    age_years = {"$divide": [{"$dateDiff": {"startDate": "$rating_date", "endDate": as_of, "unit": "day"}}, 365.25]}
    return [
        {"$match": {**RATED, "business_type": {"$in": business_types}, "rating_date": {"$ne": None}}},
        {"$set": {"age_years": age_years}},
        {"$group": {
            "_id": "$authority.name",
            "rated": {"$sum": 1},
            "median_years_since_rating": {"$median": {"input": "$age_years", "method": "approximate"}},
            "over_3_years_pct": _share({"$gt": ["$age_years", 3]}),
        }},
        {"$project": {"_id": 0, "borough": "$_id", "rated": 1, "over_3_years_pct": _pct("over_3_years_pct"),
                      "median_years_since_rating": {"$round": ["$median_years_since_rating", 2]}}},
        {"$sort": {"over_3_years_pct": -1}},
    ]


def awaiting_inspection_by_borough() -> list[dict]:
    return [
        {"$match": {"rating_status": {"$in": ["Rated", "AwaitingInspection"]}}},
        {"$group": {"_id": "$authority.name", "establishments": {"$sum": 1},
                    "awaiting_inspection": {"$sum": {"$cond": [{"$eq": ["$rating_status", "AwaitingInspection"]}, 1, 0]}}}},
        {"$project": {"_id": 0, "borough": "$_id", "establishments": 1, "awaiting_inspection": 1,
                      "awaiting_pct": {"$round": [{"$multiply": [100, {"$divide": ["$awaiting_inspection", "$establishments"]}]}, 1]}}},
        {"$sort": {"awaiting_pct": -1}},
    ]


def rating_by_inspection_year(business_types: list[str] = EATING_OUT) -> list[dict]:
    return [
        {"$match": {**RATED, "business_type": {"$in": business_types}, "rating_date": {"$ne": None}}},
        {"$group": {"_id": {"$year": "$rating_date"}, "rated": {"$sum": 1},
                    "rated_0_to_2_pct": _share({"$lte": ["$rating", 2]}), "rated_5_pct": _share({"$eq": ["$rating", 5]})}},
        {"$project": {"_id": 0, "year_rated": "$_id", "rated": 1, "rated_0_to_2_pct": _pct("rated_0_to_2_pct"), "rated_5_pct": _pct("rated_5_pct")}},
        {"$sort": {"year_rated": 1}},
    ]


def postcode_districts(min_rated: int = 150, business_types: list[str] = EATING_OUT) -> list[dict]:
    return [
        {"$match": {**RATED, "business_type": {"$in": business_types}, "postcode_district": {"$ne": None}}},
        {"$group": {"_id": "$postcode_district", "rated": {"$sum": 1}, "rated_0_to_2_pct": _share({"$lte": ["$rating", 2]}),
                    "rated_5_pct": _share({"$eq": ["$rating", 5]})}},
        {"$match": {"rated": {"$gte": min_rated}}},
        {"$project": {"_id": 0, "postcode_district": "$_id", "rated": 1, "rated_0_to_2_pct": _pct("rated_0_to_2_pct"), "rated_5_pct": _pct("rated_5_pct")}},
        {"$sort": {"rated_0_to_2_pct": -1}},
    ]


def near(longitude: float, latitude: float, metres: int, business_types: list[str] = EATING_OUT) -> list[dict]:
    """Summary of eating-out businesses within a distance of a point.

    $geoNear uses the 2dsphere index, so only nearby documents are read.
    """
    return [
        {"$geoNear": {
            "near": {"type": "Point", "coordinates": [longitude, latitude]},
            "distanceField": "distance_m",
            "maxDistance": metres,
            "spherical": True,
            "query": {**RATED, "business_type": {"$in": business_types}},
        }},
        {"$group": {"_id": None, "rated": {"$sum": 1}, "rated_5_pct": _share({"$eq": ["$rating", 5]}),
                    "rated_0_to_2": {"$sum": {"$cond": [{"$lte": ["$rating", 2]}, 1, 0]}},
                    "rated_0_to_2_pct": _share({"$lte": ["$rating", 2]}), "furthest_m": {"$max": "$distance_m"}}},
        {"$project": {"_id": 0, "rated": 1, "rated_5_pct": _pct("rated_5_pct"), "rated_0_to_2": 1, "rated_0_to_2_pct": _pct("rated_0_to_2_pct"),
                      "furthest_m": {"$round": ["$furthest_m", 0]}}},
    ]
