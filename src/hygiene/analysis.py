"""Run the aggregation pipelines and write tables, charts and a summary.

Run with:  python -m hygiene.analysis
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pymongo import MongoClient
from pymongo.collection import Collection

from hygiene import pipelines
from hygiene.config import COLLECTION, DATABASE, EATING_OUT, MONGO_URI

BLUE, ORANGE, GREY = "#1f5fa8", "#d9730d", "#9ca3af"
# Trafalgar Square, used for the distance query example.
EXAMPLE_POINT = {"name": "Trafalgar Square", "longitude": -0.1281, "latitude": 51.5080, "metres": 500}


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for a proportion, as percentages."""
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(100 * (centre - half), 1), round(100 * (centre + half), 1))


def frame(col: Collection, pipeline: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(list(col.aggregate(pipeline)))


def style(ax, title, xlabel="", ylabel=""):
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.spines[["top", "right"]].set_visible(False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("reports"))
    args = parser.parse_args()
    figures = args.out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    col = MongoClient(MONGO_URI)[DATABASE][COLLECTION]

    extract = col.find_one(sort=[("extract_date", -1)])["extract_date"].replace(tzinfo=UTC)
    two_years_ago = extract - timedelta(days=730)

    tables = {
        "rating_distribution": frame(col, pipelines.rating_distribution()),
        "by_borough": frame(col, pipelines.by_borough()),
        "by_borough_rated_last_2_years": frame(col, pipelines.by_borough(rated_since=two_years_ago)),
        "by_business_type": frame(col, pipelines.by_business_type()),
        "component_scores_by_rating": frame(col, pipelines.component_scores_by_rating()),
        "worst_component": frame(col, pipelines.worst_component()),
        "inspection_age_by_borough": frame(col, pipelines.inspection_age_by_borough(extract)),
        "awaiting_inspection_by_borough": frame(col, pipelines.awaiting_inspection_by_borough()),
        "rating_by_inspection_year": frame(col, pipelines.rating_by_inspection_year()),
        "postcode_districts": frame(col, pipelines.postcode_districts()),
    }
    for name in ("by_borough", "by_borough_rated_last_2_years"):
        ci = [wilson(k, n) for k, n in zip(tables[name]["rated_0_to_2"], tables[name]["rated"])]
        tables[name]["ci_low"], tables[name]["ci_high"] = zip(*ci)
    for name, df in tables.items():
        df.to_csv(args.out / f"{name}.csv", index=False)

    near = frame(col, pipelines.near(EXAMPLE_POINT["longitude"], EXAMPLE_POINT["latitude"], EXAMPLE_POINT["metres"])).iloc[0].to_dict()
    plan = col.database.command(
        "explain",
        {"aggregate": col.name, "pipeline": pipelines.near(EXAMPLE_POINT["longitude"], EXAMPLE_POINT["latitude"], EXAMPLE_POINT["metres"]), "cursor": {}},
        verbosity="executionStats",
    )
    plan_text = json.dumps(plan, default=str)

    # Chart 1: boroughs, with intervals.
    b = tables["by_borough"].sort_values("rated_0_to_2_pct")
    fig, ax = plt.subplots(figsize=(8, 9))
    ax.barh(b["borough"], b["rated_0_to_2_pct"], color=BLUE)
    ax.errorbar(b["rated_0_to_2_pct"], b["borough"], xerr=[b["rated_0_to_2_pct"] - b["ci_low"], b["ci_high"] - b["rated_0_to_2_pct"]],
                fmt="none", ecolor="#111827", elinewidth=1, capsize=2)
    style(ax, "Restaurants, takeaways and pubs rated 0 to 2", "% of rated businesses (line = 95% interval)")
    ax.grid(axis="x", color="#e5e7eb")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(figures / "boroughs.png", dpi=150)
    plt.close(fig)

    # Chart 2: where the low ratings are.
    points = pd.DataFrame(
        list(col.find({"rating": {"$ne": None}, "business_type": {"$in": EATING_OUT}, "location": {"$exists": True}},
                      {"_id": 0, "rating": 1, "location.coordinates": 1}))
    )
    points["lon"] = points["location"].map(lambda v: v["coordinates"][0])
    points["lat"] = points["location"].map(lambda v: v["coordinates"][1])
    points = points[points["lon"].between(-0.52, 0.34) & points["lat"].between(51.28, 51.70)]
    low = points[points["rating"] <= 2]
    fig, ax = plt.subplots(figsize=(10, 7.2))
    ax.scatter(points["lon"], points["lat"], s=1, color=GREY, alpha=0.35, label=f"Rated 3 to 5 ({len(points) - len(low):,})")
    ax.scatter(low["lon"], low["lat"], s=5, color=ORANGE, alpha=0.8, label=f"Rated 0 to 2 ({len(low):,})")
    ax.set_aspect(1 / math.cos(math.radians(51.5)))
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_title("Restaurants, takeaways and pubs in London by hygiene rating", loc="left", fontsize=12, fontweight="bold")
    ax.legend(frameon=False, markerscale=4, loc="lower right")
    fig.tight_layout()
    fig.savefig(figures / "map.png", dpi=150)
    plt.close(fig)

    # Chart 3: the three inspection scores by rating.
    c = tables["component_scores_by_rating"]
    fig, ax = plt.subplots(figsize=(8, 4))
    width = 0.27
    for i, (column, colour, label) in enumerate(
        [("hygiene", BLUE, "Food hygiene"), ("structural", GREY, "Structure and cleanliness"), ("management", ORANGE, "Confidence in management")]
    ):
        ax.bar(c["rating"] + (i - 1) * width, c[column], width, color=colour, label=label)
    style(ax, "Average inspection scores at each rating (higher is worse)", "Rating", "Average score")
    ax.grid(axis="y", color="#e5e7eb")
    ax.set_axisbelow(True)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(figures / "component_scores.png", dpi=150)
    plt.close(fig)

    # Chart 4: rating by the year it was given.
    y = tables["rating_by_inspection_year"]
    y = y[y["rated"] >= 100]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(y["year_rated"].astype(str), y["rated_0_to_2_pct"], color=BLUE)
    style(ax, "Share rated 0 to 2, by the year the current rating was given", ylabel="% of ratings given that year")
    ax.grid(axis="y", color="#e5e7eb")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(figures / "by_year_rated.png", dpi=150)
    plt.close(fig)

    dist = tables["rating_distribution"].set_index("rating")["establishments"]
    rated = int(dist[[str(i) for i in range(6)]].sum())
    eating = tables["by_borough"]
    worst = tables["worst_component"].iloc[0]
    summary = {
        "extract_date": extract.date().isoformat(),
        "establishments": int(dist.sum()),
        "rated": rated,
        "awaiting_inspection": int(dist.get("AwaitingInspection", 0)),
        "rated_5_pct": round(100 * int(dist["5"]) / rated, 1),
        "rated_0_to_2": int(dist[["0", "1", "2"]].sum()),
        "rated_0_to_2_pct": round(100 * int(dist[["0", "1", "2"]].sum()) / rated, 1),
        "eating_out_rated": int(eating["rated"].sum()),
        "eating_out_rated_0_to_2_pct": round(100 * eating["rated_0_to_2"].sum() / eating["rated"].sum(), 1),
        "with_location": col.count_documents({"location": {"$exists": True}}),
        "without_postcode": col.count_documents({"postcode": None}),
        "low_rated_worst_component": {k: int(worst[k]) for k in ("establishments", "hygiene", "structural", "management")},
        "near_example": {**EXAMPLE_POINT, **{k: float(v) for k, v in near.items()}},
        "geo_query_used_2dsphere_index": "2dsphere" in plan_text,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    for name in ("by_borough", "by_borough_rated_last_2_years"):
        print(name, tables[name].head(6).to_string(index=False), tables[name].tail(4).to_string(index=False), sep="\n")


if __name__ == "__main__":
    main()
