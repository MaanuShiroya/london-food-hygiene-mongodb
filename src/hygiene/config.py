import os

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")
DATABASE = os.environ.get("MONGO_DB", "food_hygiene")
COLLECTION = "establishments"

FILE_URL = "https://ratings.food.gov.uk/api/open-data-files/FHRS{code}en-GB.json"
# The Food Standards Agency numbers the 33 London authorities 501 to 533,
# from Barking and Dagenham to Westminster.
LONDON_AUTHORITY_CODES = list(range(501, 534))

# Businesses that serve food to eat straight away. The comparison between
# boroughs uses these so that a borough is not marked up or down for having
# more schools or more corner shops.
EATING_OUT = ["Restaurant/Cafe/Canteen", "Takeaway/sandwich shop", "Pub/bar/nightclub"]
