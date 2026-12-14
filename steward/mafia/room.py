"""Private deals in reusable rooms. All mutations run synchronously in the aiohttp event loop."""
import re
import secrets
from dataclasses import dataclass, field
from itertools import permutations

from .roles import ART, CIVILIAN, LIMIT, deck

IDLE = 12 * 60 * 60
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class RoomError(ValueError):
    pass


def check(ok, message="Это действие недоступно."):
    if not ok:
        raise RoomError(message)


def clean(value, limit):
    check(isinstance(value, str) and len(value) <= limit, "Проверьте длину текста.")
    return value.strip()


def check_pin(pin):
    check(isinstance(pin, str) and re.fullmatch(r"[0-9]{4}", pin), "Введите четыре цифры.")
    return pin


@dataclass
class Handoff:
    queue: list[dict]
    pin: str = field(repr=False)
    index: int = 0
    failures: int = 0
    retry_at: float = 0

    def view(self):
        current = self.queue[self.index] if self.index < len(self.queue) else None
        return dict(current=current, index=self.index, total=len(self.queue))

    def unlock(self, pin, now):
        check(now >= self.retry_at, "Слишком много попыток. Подождите 30 секунд.")
        if not secrets.compare_digest(self.pin, check_pin(pin)):
            self.failures += 1
            if self.failures % 5 == 0:
                self.retry_at = now + 30
            raise RoomError("Неверный PIN-код.")


@dataclass
class Room:
    code: str
    touched: float
    members: dict[int, str] = field(default_factory=dict)
    guests: list[str] = field(default_factory=list)
    host: int | None = None
    version: int = 0
    round: int = 1
    cards: list[dict] = field(default_factory=deck)
    auto: bool = True
    dealt: dict[int | str, dict] = field(default_factory=dict)
    passing: Handoff | None = None
    notes: str = ""
    offers: dict[int, dict] = field(default_factory=dict)
    selected: int | None = None

    @property
    def size(self):
        # Reserve one seat for the host, even before anyone volunteers.
        return len(self.members) + len(self.guests) - 1

    def withdraw(self, uid):
        self.offers.pop(uid, None)
        if self.selected == uid:
            self.selected = None

    def illustrated(self):
        images = self.offers[self.selected]["images"] if self.selected else {}
        return [{**c, "image": c.get("image") or images.get(c["name"])} for c in self.cards]

    def changed(self):
        self.version += 1
        if self.auto and not self.dealt:
            special = sum(c["count"] for c in self.cards if c["name"] != CIVILIAN)
            civilian = next(c for c in self.cards if c["name"] == CIVILIAN)
            civilian["count"] = max(0, self.size - special)

    def configure(self, action, body, image):
        if action == "guest":
            name = clean(body.get("name"), 32)
            check(self.size < LIMIT, "Комната заполнена.")
            check(name and all(name.casefold() != other.casefold()
                               for other in [*self.members.values(), *self.guests]),
                  "Укажите уникальное имя игрока.")
            self.guests.append(name)
        elif action == "remove_guest":
            name = body.get("name")
            check(name in self.guests)
            self.guests.remove(name)
        elif action == "select":
            token = body.get("token")
            owner = next((u for u, offer in self.offers.items() if offer["token"] == token), None)
            check(token is None or owner is not None, "Эта колода больше недоступна.")
            self.selected = owner
        elif action == "add":
            name = clean(body.get("name"), 32)
            text = clean(body.get("text", ""), 240)
            check(name and all(name.casefold() != c["name"].casefold() for c in self.cards),
                  "Укажите уникальное название роли.")
            check(len(self.cards) < len(ART) + LIMIT, "Достигнут лимит своих ролей.")
            self.cards.append(dict(name=name, text=text, count=1, art=None, image=image))
        elif action == "auto":
            self.auto = True
        else:
            card = next((c for c in self.cards if c["name"] == body.get("name")), None)
            check(card is not None)
            if action == "remove":
                check(card["art"] is None)
                self.cards.remove(card)
            else:
                count = body.get("count")
                check(action == "count" and type(count) is int and 0 <= count <= LIMIT)
                card["count"] = count
                if card["name"] == CIVILIAN:
                    self.auto = False

    def deal(self, previous, pin):
        if self.guests:
            check_pin(pin)
        # Guest names are room-local. Only integer account IDs enter active/previous.
        players = {u: name for u, name in self.members.items() if u != self.host}
        players.update({name: name for name in self.guests})
        pool = [card for card in self.illustrated() for _ in range(card["count"])]
        check(players and len(pool) == len(players), "Нужна одна карта на каждого игрока.")
        secrets.SystemRandom().shuffle(pool)
        groups = {}
        for seat, (user, card) in enumerate(zip(players, pool), 1):
            face = {k: v for k, v in card.items() if k != "count"}
            self.dealt[user] = dict(seat=seat, name=players[user], card=face)
            if isinstance(user, str):
                self.dealt[user]["guest"] = True
            if not face["image"]:
                groups.setdefault(face["art"], []).append(user)

        # Try the at most six arrangements of each set. Greedy selection
        # could force the last civilian to get their previous portrait.
        host_art = {}
        for art, users in groups.items():
            variants = (1, 2) if art is None else (0, 1, 2)
            for i in range(0, len(users), len(variants)):
                batch = users[i:i + len(variants)]
                last = [previous.get(u, {}).get(art) for u in batch]
                orders = list(permutations(variants, len(batch)))
                secrets.SystemRandom().shuffle(orders)
                host_last = previous.get(self.host, {}).get(art)
                best = min(orders, key=lambda order: (
                    sum(a == b for a, b in zip(order, last)), order[0] == host_last
                ))
                host_art.setdefault(art, best[0])
                for user, variant in zip(batch, best):
                    self.dealt[user]["card"]["variant"] = variant
                    if isinstance(user, int):
                        previous[user] = {art: variant}
        previous[self.host] = host_art
        if self.guests:
            self.passing = Handoff([self.dealt[g] for g in self.guests], pin)

    def after_deal(self, action, body, now):
        if action == "finish":
            # A forgotten PIN can end the deal only after the last card is hidden.
            check(not self.passing or self.passing.index == len(self.passing.queue))
            self.dealt.clear()
            self.passing = None
            self.notes = ""
            self.round += 1
        elif self.passing:
            if action == "next":
                check(self.passing.index < len(self.passing.queue))
                self.passing.index += 1
            else:
                check(action == "unlock")
                self.passing.unlock(body.get("pin"), now)
                self.passing = None
        elif action == "show":
            seat = body.get("seat")
            check(type(seat) is int and 1 <= seat <= len(self.dealt))
            self.passing = Handoff([list(self.dealt.values())[seat - 1]], check_pin(body.get("pin")))
        else:
            check(action == "notes")
            self.notes = clean(body.get("notes"), 4000)

    def play(self, uid, body, previous, collection, image, now):
        action = body.get("action")
        check(body.get("version") == self.version, "Состав комнаты изменился. Повторите действие.")
        if self.dealt:
            check(uid == self.host)
            self.after_deal(action, body, now)
        elif action == "offer":
            check(collection, "Сначала добавьте портреты в свою колоду.")
            self.offers[uid] = dict(token=secrets.token_urlsafe(8), images=collection)
        elif action == "withdraw":
            self.withdraw(uid)
        elif action == "host":
            check(self.host is None, "Ведущий уже выбран.")
            self.host = uid
        else:
            check(self.host == uid, "Это может сделать только ведущий.")
            if action == "resign":
                self.host = None
            elif action == "deal":
                self.deal(previous, body.get("pin"))
            else:
                self.configure(action, body, image)
        self.changed()

    def view(self, uid):
        data = dict(code=self.code, version=self.version, round=self.round,
                    host=uid == self.host, dealt=bool(self.dealt))
        if not self.dealt:
            data["offered"] = uid in self.offers
            if uid == self.host:
                data.update(cards=self.illustrated(), auto=self.auto, limit=LIMIT,
                            selected=self.offers.get(self.selected, {}).get("token"),
                            offers=[dict(token=o["token"], name=self.members[u], count=len(o["images"]))
                                    for u, o in self.offers.items()])
            data["roles"] = [c["name"] for c in self.cards]
            data.update(members=[
                dict(name=name, me=u == uid, host=u == self.host) for u, name in self.members.items()
            ])
            data["members"].extend(dict(name=name, guest=True) for name in self.guests)
        elif uid == self.host and self.passing:
            data["passing"] = self.passing.view()
        elif uid == self.host:
            data.update(notes=self.notes, players=list(self.dealt.values()))
        else:
            data.update(self.dealt[uid])
        return data


class Rooms:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.active: dict[int, Room] = {}
        self.previous: dict[int, dict] = {}

    def close(self, room):
        for uid in room.members:
            del self.active[uid]
        del self.rooms[room.code]

    def request(self, uid, name, body, now, *, collection=None, image=None):
        for old in list(self.rooms.values()):
            if now - old.touched >= IDLE:
                self.close(old)
        room = self.active.get(uid)
        if body is not None:
            action = body.get("action")
            if action in ("create", "join"):
                check(room is None, "Сначала выйдите из текущей комнаты.")
                if action == "create":
                    while True:
                        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
                        if code not in self.rooms:
                            break
                    room = self.rooms[code] = Room(code, now)
                else:
                    room = self.rooms.get(str(body.get("code")).strip().upper())
                    check(room is not None, "Комната не найдена. Проверьте код.")
                    check(not room.dealt, "Карты уже разданы.")
                    check(room.size < LIMIT, "Комната заполнена.")
                room.members[uid] = name
                self.active[uid] = room
                room.changed()
            else:
                check(room and room.code == body.get("code"), "Комната уже закрыта.")
                if action == "close":
                    check(room.host == uid and body.get("version") == room.version)
                    self.close(room)
                    return None
                if action == "leave":
                    check(not room.dealt or uid != room.host, "Сначала завершите партию.")
                    check(body.get("round", 1) == room.round and bool(body.get("dealt")) == bool(room.dealt),
                          "Состояние партии изменилось.")
                    del self.active[uid], room.members[uid]
                    room.withdraw(uid)
                    if room.host == uid:
                        room.host = None
                    if not room.members:
                        self.close(room)
                    elif not room.dealt:
                        room.changed()
                    return None
                room.play(uid, body, self.previous, collection, image, now)
        if room:
            room.touched = now
            return room.view(uid)
        return None
