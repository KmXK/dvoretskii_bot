"""A signed snapshot for a visit. No sender, account identifiers or rewards in the URL."""
import base64
import hashlib
import hmac
import json
import os
import re
from dataclasses import asdict

from aiohttp import web

from steward.helpers.webapp import get_webapp_deep_link


def _signature(payload):
    key = os.getenv("TELEGRAM_BOT_TOKEN", "").encode()
    if not key:
        raise web.HTTPServiceUnavailable(text="Приглашения пока недоступны")
    return hmac.digest(key, b"pets:v1:" + payload, hashlib.sha256)[:16]


def encode(pet, decor, secret=None):
    data = {"pet": asdict(pet), "room": decor.room, "rug": decor.rug, "toy": decor.toy, "secret": secret}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(_signature(payload) + payload).rstrip(b"=").decode()


def decode(code):
    if re.fullmatch(r"[a-zA-Z0-9_-]{24,490}", code) and len(code) % 4 != 1:
        raw = base64.urlsafe_b64decode(code + "===")
        signature, payload = raw[:16], raw[16:]
        if hmac.compare_digest(signature, _signature(payload)):
            return json.loads(payload)
    raise web.HTTPBadRequest(text="Приглашение недействительно")


def url(bot, code):
    return get_webapp_deep_link(bot, "pets_" + code if code else "pets") if bot else None


def caption(card):
    if not card:
        return "🐾 Чистые лапки"
    name = card["pet"]["name"]
    if card["secret"] is None:
        return f"🐾 {name} ждёт тебя в «Чистых лапках»! Поможешь отмыть лапки?"
    secret = " Любимое место для поглаживаний найдено ♥" if card["secret"] else ""
    return f"🐾 {name} · до и после ухода.{secret} Теперь твоя очередь!"
