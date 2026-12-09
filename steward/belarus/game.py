import json
import math
import random
from collections import defaultdict
from datetime import date, datetime
from functools import cache
from itertools import product
from pathlib import Path
from zoneinfo import ZoneInfo

from steward.data.models.belarus import BelarusDay, BelarusGuess, BelarusHistory, BelarusLocation, BelarusRotation

CAPITALS = {"Минск", "Брест", "Витебск", "Гомель", "Гродно", "Могилёв"}
CATEGORIES = ("city", "town", "country")


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Minsk")).date()


@cache
def location_catalog():
    rows = json.loads(Path(__file__).with_name("locations.json").read_text(encoding="utf-8"))["locations"]
    pools = {category: defaultdict(list) for category in CATEGORIES}
    ids = {}
    for row in rows:
        ids[row["panorama_url"]] = row["id"]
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
    return pools, ids


def location_pools():
    return location_catalog()[0]


def remember_board(history: BelarusHistory, key: str, board: BelarusDay, seen: int | None = None):
    rotation = history.rotations.setdefault(key, BelarusRotation())
    if seen is None:
        seen = int(rotation.seen, 16)
    _, ids = location_catalog()
    last = []
    for place in board.rounds:
        # A board saved by an older version can include a retired location.
        if location_id := ids.get(place.panorama_url):
            slot = history.slots.setdefault(location_id, len(history.slots))
            seen |= 1 << slot
            last.append(slot)
    rotation.seen = format(seen, "x")
    rotation.last = last


def draw_board(rng: random.Random, pools=None) -> BelarusDay:
    if pools is None:
        pools = location_pools()
    # Prefer three different regions. Late in a cycle the remaining unseen
    # locations of two categories can all be in the same oblast.
    combinations = list(product(*(pools[kind] for kind in CATEGORIES)))
    diversity = max(len(set(regions)) for regions in combinations)
    regions = rng.choice([regions for regions in combinations if len(set(regions)) == diversity])
    rounds = [rng.choice(pools[kind][region]) for kind, region in zip(CATEGORIES, regions)]
    rng.shuffle(rounds)
    return BelarusDay(rounds)


def draw_unseen_board(rng: random.Random, history: BelarusHistory, key: str) -> BelarusDay:
    pools, ids = location_catalog()
    rotation = history.rotations.get(key, BelarusRotation())
    seen = int(rotation.seen, 16)
    used = {location_id for location_id, slot in history.slots.items() if seen & (1 << slot)}
    eligible = {}
    for kind, regions in pools.items():
        fresh = {}
        for region, group in regions.items():
            choices = [p for p in group if ids[p.panorama_url] not in used]
            if choices:
                fresh[region] = choices
        if not fresh:
            # Only this category starts a new cycle. Avoid its last panorama
            # on the boundary whenever the category has another location.
            for region, group in regions.items():
                choices = []
                for place in group:
                    slot = history.slots[ids[place.panorama_url]]
                    seen &= ~(1 << slot)
                    if slot not in rotation.last:
                        choices.append(place)
                if choices:
                    fresh[region] = choices
        eligible[kind] = fresh or regions
    board = draw_board(rng, eligible)
    remember_board(history, key, board, seen)
    return board


def make_day(day: date, history: BelarusHistory | None = None) -> BelarusDay:
    rng = random.Random("belarus-day-v1/" + day.isoformat())
    if history is None:
        return draw_board(rng)
    return draw_unseen_board(rng, history, "daily")


def score_guess(target: BelarusLocation, lat: float, lon: float) -> BelarusGuess:
    delta_lat = math.radians(lat - target.lat)
    delta_lon = math.radians(lon - target.lon)
    a = (math.sin(delta_lat / 2) ** 2 + math.cos(math.radians(lat))
         * math.cos(math.radians(target.lat)) * math.sin(delta_lon / 2) ** 2)
    meters = round(12_742_000 * math.asin(math.sqrt(min(1, a))))
    points = round(1000 / (1 + max(0, meters - 100) / 10_000))
    return BelarusGuess(lat, lon, meters, points)
