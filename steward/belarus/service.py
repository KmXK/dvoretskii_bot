"""Lifecycle, guesses and rewards for Belarus games shared by Telegram and HTTP."""
import asyncio
import math
import random
import secrets
from datetime import timedelta
from weakref import WeakKeyDictionary

from steward.belarus import duel, game
from steward.data.models.belarus import BelarusAttempt, BelarusDuel, BelarusHistory, BelarusMatch, DuelPin
from steward.data.models.user import User


class RoundUnavailable(ValueError):
    """The guess does not belong to the currently playable round."""


class InvalidRound(ValueError):
    pass


class PinUnavailable(ValueError):
    pass


DUEL_REWARD = 50


def total(attempt):
    return sum(g.points for g in attempt.guesses)


def pay(repo, uid, attempt, amount):
    user = next((u for u in repo.db.users if u.id == uid), None)
    if user is None:
        user = User(uid)
        repo.db.users.append(user)
    user.monkeys += amount
    attempt.reward = amount


def duel_finished(match):
    if match.duel:
        return match.duel.phase == "finished"
    return match.guest is not None and all(
        len(match.board.attempts[str(uid)].guesses) == len(match.board.rounds)
        for uid in (match.host, match.guest)
    )


def settle_duel(repo, match):
    if not duel_finished(match):
        return
    host, guest = (match.board.attempts[str(uid)] for uid in (match.host, match.guest))
    margin = total(host) - total(guest)
    if margin > 0:
        pay(repo, match.host, host, DUEL_REWARD)
    elif margin < 0:
        pay(repo, match.guest, guest, DUEL_REWARD)


class BelarusGame:
    def __init__(self):
        self.lobby_presence = {}
        self.lock = asyncio.Lock()
        self.dirty = False

    async def flush(self, repo):
        # If disk I/O fails, keep the answer and balance together, and retry
        # persistence before serving any subsequent game request.
        if self.dirty:
            await repo.save()
            self.dirty = False

    def advance_duel(self, repo, metrics, match, now):
        live = match.duel
        auto_guesses = tuple(live.pins) if live.phase == "round" and now >= live.deadline else ()
        if not duel.advance(match, now):
            return
        self.dirty = True
        for player in auto_guesses:
            metrics.inc("belarus_duel_rounds_total", {"user_id": player})
        if live.phase != "finished":
            return
        for uid in (match.host, match.guest):
            metrics.inc("belarus_duel_games_total", {"user_id": str(uid)})
        if min(live.host_hp, live.guest_hp) == 0:
            winner = match.host if live.host_hp else match.guest
            pay(repo, winner, match.board.attempts[str(winner)], DUEL_REWARD)
            metrics.inc("belarus_duel_monkeys_total", {"user_id": str(winner)}, DUEL_REWARD)

    async def open_day(self, repo):
        date = game.today()
        key = date.isoformat()
        days = repo.db.belarus_days
        history = repo.db.belarus_history
        if history is None:
            history = BelarusHistory()
            for stamp in sorted(days):
                game.remember_board(history, "daily", days[stamp])
            for match in repo.db.belarus_matches.values():
                if match.mode == "solo":
                    game.remember_board(history, str(match.host), match.board)
            repo.db.belarus_history = history
            self.dirty = True
        if key not in days:
            days[key] = game.make_day(date, history)
            cutoff = (date - timedelta(days=7)).isoformat()
            for old in list(days):
                if old < cutoff:
                    del days[old]
            matches = repo.db.belarus_matches
            for match_id in list(matches):
                if matches[match_id].created <= cutoff:
                    del matches[match_id]
                    self.lobby_presence.pop(match_id, None)
            self.dirty = True
        await self.flush(repo)
        return key, days[key]

    async def open_match(self, repo, mode, uid):
        async with self.lock:
            stamp, _ = await self.open_day(repo)
            matches = repo.db.belarus_matches
            for mid, match in list(matches.items()):
                if match.host != uid or match.mode != mode:
                    continue
                if mode == "solo" and len(match.board.attempts[str(uid)].guesses) == 3:
                    del matches[mid]
                elif mode == "solo" or (match.guest is None and match.duel):
                    return mid, match
            mid = secrets.token_urlsafe(16)
            rng = random.SystemRandom()
            if mode == "solo":
                board = game.draw_unseen_board(rng, repo.db.belarus_history, str(uid))
            else:
                board = game.draw_board(rng)
            board.attempts[str(uid)] = BelarusAttempt()
            match = matches[mid] = BelarusMatch(mode, stamp, uid, board,
                                               duel=BelarusDuel() if mode == "duel" else None)
            self.dirty = True
            await self.flush(repo)
            return mid, match

    def visit_match(self, repo, metrics, match, mid, uid, *, join):
        if join and match.mode == "duel" and uid != match.host and match.guest is None:
            match.guest = uid
            match.board.attempts[str(uid)] = BelarusAttempt()
            self.dirty = True
        if match.duel and uid in (match.host, match.guest):
            now = duel.clock()
            if match.duel.phase == "lobby":
                seen = self.lobby_presence.setdefault(mid, {})
                seen[uid] = now
                if match.guest and all(now - seen.get(p, -math.inf) <= 8 for p in (match.host, match.guest)):
                    duel.start_round(match, now)
                    self.lobby_presence.pop(mid)
                    self.dirty = True
            self.advance_duel(repo, metrics, match, now)

    async def record_guess(self, repo, metrics, match, day, uid, number, lat, lon, *, pin, revision):
        """Apply one submission while the caller holds the game lock through snapshot creation."""
        if match and match.duel:
            now = duel.clock()
            self.advance_duel(repo, metrics, match, now)
            live = match.duel
            if live.phase == "round" and live.number == number and str(uid) not in live.guesses:
                if pin:
                    prior = live.pins.get(str(uid))
                    if prior is None or revision > prior.revision:
                        live.pins[str(uid)] = DuelPin(lat, lon, revision)
                        self.dirty = True
                else:
                    duel.submit(match, uid, lat, lon, now)
                    metrics.inc("belarus_duel_rounds_total", {"user_id": str(uid)})
                    self.dirty = True
                    self.advance_duel(repo, metrics, match, now)
            await self.flush(repo)
            if live.number != number or (str(uid) not in live.guesses and live.phase != "round"):
                raise RoundUnavailable("Раунд уже недоступен")
            return
        if pin:
            raise PinUnavailable()
        if number > 3:
            raise InvalidRound("Некорректный раунд")
        attempt = day.attempts.get(str(uid), BelarusAttempt())
        if number <= len(attempt.guesses):
            return
        if number != len(attempt.guesses) + 1:
            raise RoundUnavailable("Сначала заверши предыдущий раунд")
        guess = game.score_guess(day.rounds[number - 1], lat, lon)
        day.attempts[str(uid)] = attempt
        attempt.guesses.append(guess)
        if number == 3:
            if match is None:
                pay(repo, uid, attempt, 5 * (5 + round(total(attempt) / 300)))
                attempt.share_code = secrets.token_urlsafe(16)
            elif match.mode == "duel":
                settle_duel(repo, match)
        self.dirty = True
        await self.flush(repo)
        labels = {"user_id": str(uid)}
        prefix = "belarus" if match is None else "belarus_" + match.mode
        metrics.inc(prefix + "_rounds_total", labels)
        if number == 3:
            metrics.inc(prefix + "_games_total", labels)
            if match is None:
                metrics.inc("belarus_monkeys_total", labels, attempt.reward)
            elif match.mode == "duel" and duel_finished(match):
                for player, entry in day.attempts.items():
                    if entry.reward:
                        metrics.inc("belarus_duel_monkeys_total", {"user_id": player}, entry.reward)


# The bot command and HTTP endpoints share one lock for the same in-process repository.
_games = WeakKeyDictionary()


def game_for(repo):
    if repo not in _games:
        _games[repo] = BelarusGame()
    return _games[repo]
