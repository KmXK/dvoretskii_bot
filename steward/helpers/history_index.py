"""Opt-in per-topic FTS candidate index. Always retrieve matched IDs afresh from Telegram."""
import asyncio
import logging
import re
import secrets
import sqlite3
from contextlib import closing
from hashlib import blake2b

from steward.data.split_storage import database_directory
from steward.helpers.memory import topic_of
from steward.helpers.tg_update_helpers import get_message, message_text

logger = logging.getLogger(__name__)
WORDS = re.compile(r"\w+")
_lock = asyncio.Lock()


def key(message):
    return f"{message.chat.id}:{topic_of(message) or 0}"


def _path(token):
    if not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError("Повреждён идентификатор индекса.")
    return database_directory() / f"search-{token}.sqlite3"


def _term(token, word):
    return blake2b(word.encode(), key=bytes.fromhex(token), digest_size=12).hexdigest()


def _write(token, mid, text):
    with closing(sqlite3.connect(_path(token), timeout=1)) as db, db:
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS messages USING fts5(words)")
        if not mid:
            return
        words = set(WORDS.findall(text.casefold().replace("ё", "е")))
        if words:
            terms = " ".join(_term(token, word) for word in words)
            db.execute("INSERT OR REPLACE INTO messages(rowid,words) VALUES (?,?)", (mid, terms))
        else:
            db.execute("DELETE FROM messages WHERE rowid=?", (mid,))
        db.execute("DELETE FROM messages WHERE rowid < ?", (mid - 100000,))


def _lookup(token, alternatives, before):
    # The MATCH expression contains generated tokens only. Punctuation is checked on live text.
    groups = []
    for phrase, terms in alternatives:
        if phrase:
            terms = [{w} for w in WORDS.findall(phrase)]
        if terms:
            groups.append("(" + " AND ".join(
                "(" + " OR ".join(_term(token, w) for w in forms) + ")" for forms in terms
            ) + ")")
    if not groups or not _path(token).exists():
        return []
    with closing(sqlite3.connect(_path(token), timeout=1)) as db:
        return [r[0] for r in db.execute(
            "SELECT rowid FROM messages WHERE messages MATCH ? AND rowid < ? ORDER BY rowid DESC LIMIT 200",
            (" OR ".join(groups), before),
        )]


def preview(ctx, enabled):
    if not (ctx.repository.is_chat_admin(ctx.user_id, ctx.chat_id) or ctx.request_cache.get("chat_manager")):
        raise ValueError("Управлять индексом может администратор беседы.")
    if enabled:
        return ("Включить поиск по новым сообщениям этой темы? Бот будет хранить номера и отпечатки слов "
                "из текста и подписей в пределах последних 100 тысяч номеров сообщений. "
                "При удалении сообщения отпечатки могут остаться до очистки. Исходный текст читается из Telegram.")
    return "Отключить индексацию и удалить поисковый индекс этой темы?"


async def configure(ctx, enabled):
    preview(ctx, enabled)
    scope = key(get_message(ctx.update))
    indexes = ctx.repository.db.history_indexes
    async with _lock:
        try:
            if enabled:
                token = indexes.get(scope) or secrets.token_hex(16)
                await asyncio.to_thread(_write, token, 0, "")
                indexes[scope] = token
            elif scope in indexes:
                await asyncio.to_thread(_path(indexes[scope]).unlink, missing_ok=True)
                del indexes[scope]
            await ctx.repository.save()
        except (sqlite3.Error, OSError) as exc:
            raise ValueError("Не удалось изменить индекс переписки.") from exc
    return "Индексация включена для новых сообщений." if enabled else "Индекс этой темы удалён."


async def observe(repo, message):
    if not repo.db.history_indexes or not message:
        return
    scope = key(message)
    if scope not in repo.db.history_indexes:
        return
    from steward.features.ai import AIFeature

    if not repo.is_capability_enabled(message.chat.id, AIFeature):
        return
    async with _lock:
        if token := repo.db.history_indexes.get(scope):
            try:
                await asyncio.to_thread(_write, token, message.id, message_text(message) or "")
            except (sqlite3.Error, OSError, ValueError):
                logger.warning("Message index unavailable")


async def candidates(ctx, alternatives, before):
    token = ctx.repository.db.history_indexes.get(key(ctx.message))
    if not token:
        return []
    try:
        return await asyncio.to_thread(_lookup, token, alternatives, before)
    except (sqlite3.Error, OSError, ValueError):
        logger.warning("Cannot read message index")
        return []
