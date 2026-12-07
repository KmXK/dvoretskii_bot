import json
import math
import random
from collections import defaultdict
from datetime import date, datetime
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from steward.data.models.belarus import BelarusDay, BelarusGuess, BelarusLocation

CAPITALS = {"Минск", "Брест", "Витебск", "Гомель", "Гродно", "Могилёв"}
CATEGORIES = ("city", "town", "country")


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Minsk")).date()


@cache
def location_pools():
    rows = json.loads(Path(__file__).with_name("locations.json").read_text(encoding="utf-8"))["locations"]
    pools = {category: defaultdict(list) for category in CATEGORIES}
    for row in rows:
        if row["settlement"] in CAPITALS:
            category = "city"
        elif row["settlement_type"] in {"город", "городской посёлок", "посёлок"}:
            category = "town"
        else:
            category = "country"
        # Minsk and the surrounding oblast count as one geographical region.
        region = "BY-MI" if row["region_code"] == "BY-HM" else row["region_code"]
        pools[category][region].append(BelarusLocation(
            row["lat"], row["lon"], row["settlement"], row["region"], row["panorama_url"],
        ))
    return pools


def make_day(day: date) -> BelarusDay:
    rng = random.Random("belarus-day-v1/" + day.isoformat())
    return draw_board(rng)


def draw_board(rng: random.Random) -> BelarusDay:
    pools = location_pools()
    # Pick a feasible assignment uniformly, independent of the number of pictures in an oblast.
    combinations = [(a, b, c) for a in pools["city"] for b in pools["town"]
                    for c in pools["country"] if len({a, b, c}) == 3]
    regions = rng.choice(combinations)
    rounds = [rng.choice(pools[kind][region]) for kind, region in zip(CATEGORIES, regions)]
    rng.shuffle(rounds)
    return BelarusDay(rounds)


def score_guess(target: BelarusLocation, lat: float, lon: float) -> BelarusGuess:
    delta_lat = math.radians(lat - target.lat)
    delta_lon = math.radians(lon - target.lon)
    a = (math.sin(delta_lat / 2) ** 2 + math.cos(math.radians(lat))
         * math.cos(math.radians(target.lat)) * math.sin(delta_lon / 2) ** 2)
    meters = round(12_742_000 * math.asin(math.sqrt(min(1, a))))
    points = round(1000 / (1 + max(0, meters - 100) / 10_000))
    return BelarusGuess(lat, lon, meters, points)
