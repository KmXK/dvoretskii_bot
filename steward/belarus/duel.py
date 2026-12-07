"""Server-clock rules for simultaneous two-player panorama duels."""
import math
import secrets
from dataclasses import asdict
from time import time as clock

from steward.belarus import game

ROUND_SECONDS = 60
REPLY_SECONDS = 15
REVIEW_SECONDS = 7


def multiplier(number):
    return 1 + max(0, number - 4) * .5


def start_round(match, start):
    duel = match.duel
    duel.number += 1
    if duel.number > len(match.board.rounds):
        used = {p.panorama_url for p in match.board.rounds}
        pools = game.location_pools()
        pool = pools[secrets.choice(game.CATEGORIES)]
        choices = [p for p in secrets.choice(list(pool.values())) if p.panorama_url not in used]
        if not choices:
            choices = [p for regions in pools.values() for group in regions.values()
                       for p in group if p.panorama_url not in used]
        if not choices:
            choices = match.board.rounds
        match.board.rounds.append(secrets.choice(choices))
    duel.phase = "round"
    duel.deadline = start + ROUND_SECONDS
    duel.guesses = {}
    duel.pins = {}
    duel.damage = 0
    duel.hit = None


def points_for(match, lat, lon):
    guess = game.score_guess(match.board.rounds[match.duel.number - 1], lat, lon)
    guess.points *= 5
    return guess


def submit(match, uid, lat, lon, now):
    duel = match.duel
    duel.pins.pop(str(uid), None)
    duel.guesses[str(uid)] = points_for(match, lat, lon)
    if len(duel.guesses) == 1:
        duel.deadline = min(duel.deadline, now + REPLY_SECONDS)
    else:
        duel.deadline = now


def advance(match, now):
    """Catch up from persisted deadlines, including time spent offline."""
    duel = match.duel
    changed = False
    while duel.phase in ("round", "review") and now >= duel.deadline:
        changed = True
        if duel.phase == "review":
            start_round(match, duel.deadline)
            continue
        for player, pin in duel.pins.items():
            duel.guesses[player] = points_for(match, pin.lat, pin.lon)
        duel.pins.clear()
        scores = [duel.guesses[str(p)].points if str(p) in duel.guesses else 0
                  for p in (match.host, match.guest)]
        margin = scores[0] - scores[1]
        duel.damage = math.floor(abs(margin) * multiplier(duel.number) + .5)
        if margin > 0:
            duel.hit = match.guest
            duel.guest_hp = max(0, duel.guest_hp - duel.damage)
        elif margin < 0:
            duel.hit = match.host
            duel.host_hp = max(0, duel.host_hp - duel.damage)
        duel.empty_rounds = 0 if duel.guesses else duel.empty_rounds + 1
        if min(duel.host_hp, duel.guest_hp) == 0 or duel.empty_rounds >= 2:
            duel.phase = "finished"
        else:
            duel.phase = "review"
            duel.deadline += REVIEW_SECONDS
    return changed


def snapshot(match, uid):
    duel = match.duel
    is_host = uid == match.host
    other = match.guest if is_host else match.host
    data = dict(phase=duel.phase, number=duel.number, deadline=duel.deadline,
                server_time=clock(), hp=duel.host_hp if is_host else duel.guest_hp,
                opponent_hp=duel.guest_hp if is_host else duel.host_hp,
                multiplier=multiplier(duel.number), locked=str(uid) in duel.guesses,
                opponent_locked=str(other) in duel.guesses, current=None,
                reward=match.board.attempts[str(uid)].reward)
    if duel.phase == "lobby":
        return data
    place = match.board.rounds[duel.number - 1]
    if duel.phase == "round":
        pin = duel.pins.get(str(uid))
        data["pin"] = asdict(pin) if pin else None
        data["current"] = dict(number=duel.number, point=[place.lat, place.lon], panorama=place.panorama_url)
    else:
        def mark(player):
            guess = duel.guesses.get(str(player))
            return asdict(guess) if guess else None
        data["result"] = dict(target=[place.lat, place.lon], settlement=place.settlement,
                              region=place.region, mine=mark(uid), opponent=mark(other),
                              damage=duel.damage, hit_me=duel.hit == uid)
    return data
