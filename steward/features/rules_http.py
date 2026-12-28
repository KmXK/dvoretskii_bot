"""Authenticated editor for chat-scoped auto replies."""

import asyncio
import hashlib
import re
import secrets
from dataclasses import replace

import regex
from aiohttp import web
from telegram import InputFile
from telegram.error import TelegramError

from steward.api.auth import require_user
from steward.data.chat_access import can_manage
from steward.data.models.rule import Response, Rule, RulePattern
from steward.features.rule import RuleFeature, _member_chats
from steward.features.rule_media import (
    Draft,
    describe,
    drafts,
    from_message,
    prune,
    return_button,
    send_media,
)
from steward.framework.collection import ListCollection
from steward.framework.text import send_text

LOCK = web.AppKey("rules_lock", asyncio.Lock)
MAX_FILE = 10 * 1024 * 1024


def check(ok, message="Некорректные данные"):
    if not ok:
        raise ValueError(message)


def version(rule):
    return hashlib.sha256(repr(rule).encode()).hexdigest()[:20]


def permissions(rule, chat, user, admin, global_admin):
    editable = global_admin or rule.owner_id == user or (admin and str(chat) not in rule.shared_by)
    local = editable or admin or rule.shared_by.get(str(chat)) == user
    return editable, local


def serialize(rule, chat, visible, user, admin, global_admin):
    editable, local = permissions(rule, chat, user, admin, global_admin)
    return dict(
        id=rule.id,
        revision=version(rule),
        key=rule.pattern.phrase or rule.pattern.regex,
        mode=rule.pattern.mode,
        sensitive=not rule.pattern.ignore_case_flag,
        users=sorted(rule.from_users),
        on=chat not in rule.paused_chats,
        shared=len(rule.chats) > 1,
        chats=sorted(rule.chats & visible),
        editable=editable,
        local=local,
        answers=[describe(r, index=i) for i, r in enumerate(rule.responses)],
    )


def parse_rule(data, old, chat, user, allowed, draft):
    key, mode = data["key"], data["mode"]
    check(isinstance(key, str) and key.strip() and len(key) <= 512, "Введите фразу до 512 символов")
    check(mode in ("contains", "exact", "regex") and type(data["sensitive"]) is bool)
    pattern = {"contains": re.escape(key), "exact": r"\A" + re.escape(key) + r"\Z", "regex": key}[mode]
    try:
        re.compile(pattern)
        regex.compile(pattern)
    except (re.error, regex.error, OverflowError, RecursionError):
        raise ValueError("Ошибка в регулярном выражении")
    check(isinstance(data["users"], list) and all(type(i) is int for i in data["users"]))
    users = set(data["users"])
    check(users and users <= allowed | {0} | (old.from_users if old else set()), "Выберите отправителей")
    check(isinstance(data["answers"], list) and 1 <= len(data["answers"]) <= 50, "Нужно от 1 до 50 ответов")
    answers = []
    for item in data["answers"]:
        weight = item["weight"]
        check(type(weight) is int and 0 <= weight <= 1000, "Проверьте проценты")
        if "text" in item:
            text = item["text"]
            check(isinstance(text, str) and text.strip() and len(text) <= 4096, "Проверьте текст ответа")
            answer = Response(0, 0, weight, text=text)
        elif "token" in item:
            check(draft and item["token"] in draft.attachments, "Срок хранения вложения истёк")
            answer = replace(draft.attachments[item["token"]], probability=weight)
        else:
            i = item["index"]
            check(old and type(i) is int and 0 <= i < len(old.responses))
            answer = replace(old.responses[i], probability=weight)
        answers.append(answer)
    check(sum(r.probability for r in answers) <= 1000, "Сумма превышает 100%")
    base = old or Rule(set(), RulePattern(), [], [], chats={chat}, owner_id=user)
    return replace(
        base,
        from_users=users,
        responses=answers,
        pattern=RulePattern(pattern, int(not data["sensitive"]), mode, key if mode != "regex" else ""),
    )


async def upload(request, bot, user, draft):
    check(len(draft.attachments) < 50, "Лимит вложений исчерпан")
    reader = await request.multipart()
    part = await reader.next()
    check(part and part.filename)
    media = part.headers.get("Content-Type", "").split("/")[0]
    kind = {"image": "photo", "video": "video", "audio": "audio"}.get(media)
    check(kind, "Выберите фото, видео или аудио")
    content = bytearray()
    while chunk := await part.read_chunk():
        content.extend(chunk)
        check(len(content) <= MAX_FILE, "Для файлов больше 10 МБ используйте чат с ботом")
    check(content, "Файл пуст")
    msg = await getattr(bot, f"send_{kind}")(user, InputFile(bytes(content), filename=part.filename))
    response = from_message(msg)
    check(response, "Telegram не принял вложение")
    return web.json_response(draft.attach(response))


async def member(bot, user, chat):
    if chat == user:
        return
    person = await bot.get_chat_member(chat, user)
    if person.status not in ("member", "administrator", "creator") and not getattr(
        person, "is_member", False
    ):
        raise web.HTTPForbidden()


async def handle(request):
    user = require_user(request)
    repo, bot = request.app["repository"], request.app["bot"]
    chat = int(request.match_info["chat"])
    if not repo.has_permission(user, "rules.manage"):
        raise web.HTTPForbidden()
    chats = {c.id: c.name for c in _member_chats(repo, user) if c.id < 0}
    chats[user] = "Личный чат"
    chats = {c: name for c, name in chats.items() if repo.is_capability_enabled(c, RuleFeature)}
    if chat not in chats:
        raise web.HTTPForbidden()
    await member(bot, user, chat)
    people = {
        u.id: ("@" + u.username if u.username else u.first_name or str(u.id))
        for u in repo.users_in_chat(chat)
    }
    people.setdefault(user, "Я")
    prune()
    key = request.query.get("draft")
    draft = drafts.get(key)
    if key and (not draft or (draft.user, draft.chat) != (user, chat)):
        return web.json_response({"error": "Черновик недоступен. Откройте /rules заново."}, status=410)
    if request.method == "GET":
        admin = await can_manage(repo, bot, user, chat)
        rules = [
            serialize(r, chat, set(chats), user, admin, repo.is_admin(user))
            for r in repo.db.rules
            if chat in r.chats
        ]
        return web.json_response(
            dict(
                chats=chats,
                people=people,
                rules=rules,
                form=draft.form if draft else None,
                received=received(draft) if draft else [],
            )
        )
    if request.content_type == "multipart/form-data":
        check(draft)
        return await upload(request, bot, user, draft)
    check(request.content_type == "application/json")
    body = await request.json()
    check(isinstance(body, dict))
    action = body["action"]
    if action == "begin":
        owned = [k for k, d in drafts.items() if d.user == user]
        if len(owned) >= 10:
            drafts.pop(owned[0])
        key = secrets.token_hex(12)
        drafts[key] = Draft(user, chat)
        return web.json_response({"key": key})
    if action == "prompt":
        check(draft and body["kind"] in ("media", "reaction") and isinstance(body["form"], dict))
        prompt = (
            "Поставьте обычную реакцию на это сообщение."
            if body["kind"] == "reaction"
            else "Отправьте фото, видео, аудио или стикер ответом на это сообщение."
        )
        sent = await send_text(bot, user, prompt, reply_markup=return_button(bot, chat, key))
        draft.prompt, draft.kind, draft.form = sent.message_id, body["kind"], body["form"]
        draft.received.clear()
        return web.json_response({"url": f"https://t.me/{bot.username}"})
    if action == "collect":
        check(draft)
        return web.json_response({"received": received(draft)})
    if action == "media":
        if "token" in body:
            check(draft and body["token"] in draft.attachments)
            answer = draft.attachments[body["token"]]
        else:
            rule = current(repo, chat, body)
            i = body["index"]
            check(type(i) is int and 0 <= i < len(rule.responses))
            answer = rule.responses[i]
        mime = {"photo": "image/jpeg", "video": "video/mp4", "audio": "audio/mpeg"}.get(answer.media_type)
        check(mime and answer.file_id)
        file = await bot.get_file(answer.file_id)
        check(file.file_size and file.file_size <= MAX_FILE, "Откройте медиа в Telegram")
        return web.Response(
            body=bytes(await file.download_as_bytearray()),
            content_type=mime,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
    if action == "preview":
        rule = current(repo, chat, body)
        index = body["index"]
        check(type(index) is int and 0 <= index < len(rule.responses))
        answer = rule.responses[index]
        if answer.file_id:
            await send_media(bot, user, answer)
        elif answer.from_chat_id and answer.message_id:
            await bot.copy_message(user, answer.from_chat_id, answer.message_id)
        else:
            raise ValueError("Нет вложения")
        return web.json_response({"url": f"https://t.me/{bot.username}"})
    if action == "share":
        dest = body["targets"]
        check(isinstance(dest, list) and dest and all(type(i) is int for i in dest))
        check(set(dest) <= chats.keys() - {chat})
        for target in set(dest):
            await member(bot, user, target)
    admin = await can_manage(repo, bot, user, chat) if action != "share" else False
    async with request.app[LOCK]:
        original = list(repo.db.rules)
        apply(repo, body, chat, user, admin, set(people), draft)
        try:
            await repo.save()
        except BaseException:
            repo.db.rules[:] = original
            raise
        if key and action == "save":
            drafts.pop(key, None)
    return web.json_response({"ok": True})


def received(draft):
    return [describe(draft.attachments[t], token=t) for t in draft.received]


def current(repo, chat, ref):
    rule = next((r for r in repo.db.rules if r.id == ref["id"] and chat in r.chats), None)
    check(rule and version(rule) == ref["revision"], "Правило изменилось. Обновите список.")
    return rule


def apply(repo, body, chat, user, admin, people, draft):
    action = body["action"]
    rules = repo.db.rules
    if action == "share":
        check(isinstance(body["rules"], list) and body["rules"])
        selected = {r.id: r for ref in body["rules"] if (r := current(repo, chat, ref))}
        targets = set(body["targets"])
        for rule in selected.values():
            if targets - rule.chats:
                rules[rules.index(rule)] = replace(
                    rule,
                    chats=rule.chats | targets,
                    shared_by=rule.shared_by | {str(c): user for c in targets - rule.chats},
                    paused_chats=rule.paused_chats - (targets - rule.chats),
                )
        return
    old = current(repo, chat, body) if body.get("id") is not None else None
    if old:
        editable, local = permissions(old, chat, user, admin, repo.is_admin(user))
        if not local or (action == "save" and not editable):
            raise web.HTTPForbidden()
    if action == "save":
        new = parse_rule(body, old, chat, user, people, draft)
        if not old:
            ListCollection(repo, "rules").add(new)
            return
    elif action == "toggle" and old:
        new = replace(old, paused_chats=old.paused_chats ^ {chat})
    elif action == "remove" and old:
        if old.chats == {chat}:
            rules.remove(old)
            return
        new = replace(
            old,
            chats=old.chats - {chat},
            paused_chats=old.paused_chats - {chat},
            shared_by={k: v for k, v in old.shared_by.items() if k != str(chat)},
        )
    else:
        raise ValueError("Неизвестное действие")
    rules[rules.index(old)] = new


async def endpoint(request):
    try:
        return await handle(request)
    except web.HTTPForbidden:
        return web.json_response({"error": "Нет доступа к правилам этого чата"}, status=403)
    except TelegramError:
        return web.json_response(
            {"error": "Telegram не выполнил запрос. Проверьте доступ к чату и запустите бота в личке."},
            status=502,
        )
    except (TypeError, KeyError, AttributeError):
        return web.json_response({"error": "Некорректные данные"}, status=400)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


def register_routes(app):
    app[LOCK] = asyncio.Lock()
    path = r"/api/rules/{chat:-?\d+}"
    app.router.add_get(path, endpoint, allow_head=False)
    app.router.add_post(path, endpoint)
