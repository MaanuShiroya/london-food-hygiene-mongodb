# London food hygiene ratings in MongoDB

Every food business in the UK is inspected by its council and given a hygiene rating from 0 to 5. This project loads the Food Standards Agency's open data for all 33 London authorities (82,168 businesses, extract of 26 December 2026) into MongoDB and uses the aggregation framework to answer three questions: how do boroughs compare, what actually causes a low rating, and how up to date are the ratings.

The data is real and public. Every number below is produced by the code in this repository and saved in [`reports/`](reports/).

![Map](reports/figures/map.png)

## What the data shows

**Most places are fine.** Of 72,055 rated businesses, 68.6% hold the top rating of 5, and 4,199 (5.8%) are rated 0 to 2, which means improvement is necessary. A further 7,292 are still waiting for their first inspection.

**Boroughs differ a lot.** Among rated restaurants, takeaways and pubs (36,396 businesses):

| Borough | Rated | Rated 0 to 2 | 95% interval |
| --- | --- | --- | --- |
| Ealing | 1,386 | 18.8% | 16.9 to 21.0 |
| Newham | 1,066 | 12.9% | 11.1 to 15.1 |
| Waltham Forest | 927 | 11.4% | 9.5 to 13.6 |
| ... | | | |
| Richmond-Upon-Thames | 560 | 1.8% | 1.0 to 3.3 |
| Bromley | 1,098 | 1.5% | 0.9 to 2.4 |
| Kensington and Chelsea | 1,115 | 1.2% | 0.7 to 2.0 |

London overall is 6.5%. The intervals at the two ends do not overlap, so the gap is not down to chance ([all 33 boroughs](reports/by_borough.csv)).

![Boroughs](reports/figures/boroughs.png)

**A low rating is usually about management, not dirt.** Each inspection scores three things: food handling, the condition of the premises, and confidence in management (records, training, whether problems will be fixed). For the 4,167 businesses rated 0 to 2 with published scores, the worst of the three was confidence in management in 2,008 cases and the premises in 1,935. Food handling itself was the worst score in only 792. Businesses rated 1 average 19.5 on management against 10.3 on food handling (higher is worse).

![Component scores](reports/figures/component_scores.png)

**By type of business.** Small retailers (9.5% rated 0 to 2) and takeaways (8.1%) do worst; restaurants and cafes are at 6.4%, pubs 3.9%, and schools 1.1%.

**Ratings are not equally fresh.** In Camden, 21.8% of eating-out ratings are more than three years old and 20.2% of all businesses are still awaiting a first inspection. In Sutton and Waltham Forest no eating-out rating is older than three years.

## A trap in this data

The share rated 0 to 2 depends heavily on when the rating was given:

| Year current rating was given | Ratings | Rated 0 to 2 |
| --- | --- | --- |
| 2023 | 1,112 | 1.0% |
| 2024 | 3,733 | 1.4% |
| 2025 | 12,891 | 4.1% |
| 2026 | 17,378 | 10.2% |

This does not mean hygiene collapsed in 2026. The file holds only each business's *current* rating. Poorly rated businesses are re-inspected sooner, and those that improve get a new rating with a new date, so an old rating that is still current is almost always a good one. Old ratings are the survivors.

It matters for the borough comparison, because a borough that inspects less often will carry more old, good ratings. So the comparison was repeated using only ratings given in the last two years ([table](reports/by_borough_rated_last_2_years.csv)). Ealing is still highest (21.0%) and Kensington and Chelsea still lowest (1.2%), but Camden moves from 9.0% to 13.3% and third place, which fits its inspection backlog.

## How it is built

| Step | What it does | Code |
| --- | --- | --- |
| Ingest | Downloads the 33 JSON files, gives text fields real types (dates, integers), builds a GeoJSON point, and upserts each business by its FHRS id | [`ingest.py`](src/hygiene/ingest.py) |
| Pipelines | Ten aggregation pipelines, one function each | [`pipelines.py`](src/hygiene/pipelines.py) |
| Analysis | Runs the pipelines, adds confidence intervals, writes CSVs and charts | [`analysis.py`](src/hygiene/analysis.py) |

A stored document:

```json
{
  "_id": 1,
  "name": "...",
  "business_type": "Restaurant/Cafe/Canteen",
  "authority": {"code": 506, "name": "Camden"},
  "postcode": "WC2N 5DU",
  "postcode_district": "WC2N",
  "rating": 5,
  "rating_status": "Rated",
  "rating_date": "2026-06-01T00:00:00Z",
  "scores": {"hygiene": 0, "structural": 5, "management": 0},
  "location": {"type": "Point", "coordinates": [-0.1281, 51.508]}
}
```

Points worth knowing:

- **Why MongoDB.** The source is nested JSON in which fields come and go: 10,961 records have no postcode, 14,768 have no coordinates, and scores exist only for rated businesses. Documents hold that without a wide table of nulls.
- **The load can be re-run.** Writes are bulk upserts keyed on the FHRS id. Loading the same files twice inserted 82,168 documents the first time and changed 0 the second.
- **The rating is stored as two fields.** `rating` is a number or null; `rating_status` keeps the reason there is no number (awaiting inspection, exempt). Averaging a field that mixes numbers and words silently drops rows.
- **Geospatial index.** A `2dsphere` index supports distance queries. Example: within 500 m of Trafalgar Square there are 525 rated eating-out businesses, 52 of them (9.9%) rated 0 to 2. The query plan confirms the index is used.
- **Aggregation features used.** `$group` with conditional sums, `$setWindowFields`, `$dateDiff`, `$median`, `$geoNear`, `$ifNull`.

## Run it

Needs Python 3.10 or later and a MongoDB server (7.0 or later for `$median`). The numbers here came from MongoDB 8.0.

```bash
docker run -d -p 27017:27017 mongo:8        # or any MongoDB; set MONGO_URI to point elsewhere
pip install -r requirements.txt
export PYTHONPATH=src

python -m hygiene.ingest        # downloads about 50 MB and loads it
python -m hygiene.analysis      # writes reports/
pytest                          # 17 tests
```

The FSA updates the files daily, so a fresh run will give slightly different numbers.

## Tests

7 tests cover the document reshaping without a database. 10 run each pipeline against a real MongoDB server on a small made-up fixture where the right answer can be worked out by hand, and are skipped if no server is running. GitHub Actions starts a MongoDB container so they always run there.

## Limits

- A rating is a snapshot from the day of inspection, and councils differ in how often and how strictly they inspect. Differences between boroughs describe ratings, and are not proof of differences in the food.
- The file has current ratings only, with no history, so nothing here shows whether a business or a borough is improving.
- Scotland uses a different scheme; this covers London only.
- No business is named in this analysis. Individual ratings are public on the FSA website.

## Data source

[Food Hygiene Rating Scheme open data](https://ratings.food.gov.uk/open-data), Food Standards Agency, published under the Open Government Licence v3.0. The raw files are downloaded by the ingest step and are not stored in this repository.
