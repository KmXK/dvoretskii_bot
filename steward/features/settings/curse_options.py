"""Existing shared /curse data. A local chat grant alone cannot edit it."""
from math import isfinite

from steward.data.models.curse import CursePunishment
from steward.framework.collection import ListCollection
from steward.helpers.validation import Error

_WORDS = {"add": ("Добавить", "Слова через пробел"), "remove": ("Убрать", "Слова через пробел")}
ACTIONS = {
    "words": _WORDS,
    "ignore": _WORDS,
    "punishment": {
        "add": ("Добавить", "Количество и название, например 5 приседаний"),
        "title": ("Название", "Номер и новое название"),
        "coeff": ("Количество за один мат", "Номер и новое количество"),
        "weight": ("Вес при выборе", "Номер и новый вес"),
    },
    "percent": {"on": ("Начислять", "@username или ID участника"), "off": ("Отключить", "@username или ID участника")},
}


def controls(repo, user_id, option):
    if repo.is_admin(user_id) or "curse.manage" in repo.permissions_of(user_id):
        return ACTIONS.get(option, {})
    return {}


def apply(repo, user_id, chat_id, option, action, raw):
    from steward.features.curse import _parse_punishment_field, _parse_words, CurseFeature

    if action not in controls(repo, user_id, option) or not repo.is_capability_enabled(chat_id, CurseFeature):
        raise PermissionError("Изменения недоступны")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 2000:
        raise ValueError("Нужно от 1 до 2000 символов")
    db = repo.db
    if option in ("words", "ignore"):
        words = db.curse_words if option == "words" else db.curse_ignore_words
        change = words.update if action == "add" else words.difference_update
        change(_parse_words(raw))
        return
    if option == "percent":
        user = repo.find_user_in_chat(raw, chat_id)
        participant = next((p for p in db.curse_participants if user and p.user_id == user.id), None)
        if not participant:
            raise ValueError("В этом чате нет такого подписчика")
        participant.interest_enabled = action == "on"
        return
    number, _, value = raw.strip().partition(" ")
    if not number.isdecimal() or int(number) <= 0 or not value.strip():
        raise ValueError("Нужны положительное целое число и значение через пробел")
    punishments = ListCollection(repo, "curse_punishments")
    if action == "add":
        punishments.add(CursePunishment(id=0, coeff=int(number), title=value.strip()))
        return
    target = punishments.find_by(id=int(number))
    if not target:
        raise ValueError("Наказание не найдено")
    parsed = _parse_punishment_field(action, value)
    if isinstance(parsed, Error):
        raise ValueError(parsed.message)
    if action == "weight" and not isfinite(parsed):
        raise ValueError("Нужен конечный вес")
    setattr(target, "selection_weight" if action == "weight" else action, parsed)
