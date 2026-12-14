"""One private deal per room. All mutations run synchronously in the aiohttp event loop."""
import secrets
from dataclasses import dataclass, field
from itertools import permutations

from .roles import ART, CIVILIAN, LIMIT, PRESETS, deck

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


@dataclass
class Room:
    code: str
    touched: float
    members: dict[int, str] = field(default_factory=dict)
    host: int | None = None
    version: int = 0
    preset: str = "classic"
    cards: list[dict] = field(default_factory=lambda: deck("classic"))
    auto: bool = True
    dealt: dict[int, dict] = field(default_factory=dict)
    notes: str = ""
    offers: dict[int, dict] = field(default_factory=dict)
    selected: int | None = None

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
            civilian["count"] = max(0, len(self.members) - 1 - special)

    def configure(self, action, body, image):
        if action == "select":
            token = body.get("token")
            owner = next((u for u, offer in self.offers.items() if offer["token"] == token), None)
            check(token is None or owner is not None, "Эта колода больше недоступна.")
            self.selected = owner
        elif action == "preset":
            key = body.get("preset")
            check(isinstance(key, str) and key in PRESETS)
            self.preset, self.cards, self.auto = key, deck(key), True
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

    def deal(self, previous):
        players = [u for u in self.members if u != self.host]
        pool = [card for card in self.illustrated() for _ in range(card["count"])]
        check(players and len(pool) == len(players), "Нужна одна карта на каждого игрока.")
        secrets.SystemRandom().shuffle(pool)
        groups = {}
        for seat, (user, card) in enumerate(zip(players, pool), 1):
            face = {k: v for k, v in card.items() if k != "count"}
            self.dealt[user] = dict(seat=seat, name=self.members[user], card=face)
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
                    previous[user] = {art: variant}
        previous[self.host] = host_art
        self.offers.clear()
        self.selected = None

    def play(self, uid, body, previous, collection, image):
        action = body.get("action")
        check(body.get("version") == self.version, "Состав комнаты изменился. Повторите действие.")
        if self.dealt:
            check(uid == self.host and action == "notes")
            self.notes = clean(body.get("notes"), 4000)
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
                self.deal(previous)
            else:
                self.configure(action, body, image)
        self.changed()

    def view(self, uid):
        data = dict(code=self.code, version=self.version, host=uid == self.host,
                    preset=self.preset, dealt=bool(self.dealt))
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
                    check(len(room.members) <= LIMIT, "Комната заполнена.")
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
                    check(not room.dealt or uid != room.host, "Сначала закройте партию.")
                    check(bool(body.get("dealt")) == bool(room.dealt), "Состояние партии изменилось.")
                    del self.active[uid], room.members[uid]
                    room.withdraw(uid)
                    if room.host == uid:
                        room.host = None
                    if not room.members:
                        self.close(room)
                    elif not room.dealt:
                        room.changed()
                    return None
                room.play(uid, body, self.previous, collection, image)
        if room:
            room.touched = now
            return room.view(uid)
        return None
