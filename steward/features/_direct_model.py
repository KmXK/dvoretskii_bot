"""One text question to a named model, without the agent or its fallback chain."""
import asyncio
import logging
import re

from steward.helpers.ai import OpenRouterModel, make_openrouter_query

from steward.helpers.ai_context import _get_message_by_id, _history_reply_id, remember_ai_reply
from steward.helpers.ai_address import BUTLER_ADDRESS
from steward.helpers.chat_history import in_topic
from steward.helpers.memory import topic_of
from steward.helpers.tg_update_helpers import local_reply

logger = logging.getLogger(__name__)

_MODELS = {
    ("дипсик", "deepseek"): ("DeepSeek", OpenRouterModel.DEEPSEEK),
    ("грок", "grok"): ("Grok", OpenRouterModel.GROK_4_FAST),
    ("кими", "kimi"): ("Kimi", "moonshotai/kimi-k3.2-flash"),
    ("квен", "qwen"): ("Qwen", "qwen/qwen4-max"),
}
_BY_NAME = {name: target for names, target in _MODELS.items() for name in names}
MODEL_ADDRESS = re.compile(r"^\s*(" + "|".join(_BY_NAME) + r")(?:[\s,.:;!?…—–-]+|$)", re.I)


_BY_HANDLER = {f"direct:{name}": (name, model) for name, model in _MODELS.values()}


def model_request(ctx):
    msg = ctx.message
    if not msg or not msg.text:
        return None
    if address := MODEL_ADDRESS.match(msg.text):
        return _BY_NAME[address[1].lower()], msg.text[address.end():].strip()
    if msg.text.lstrip().startswith("/") or BUTLER_ADDRESS.match(msg.text):
        return None
    reply = local_reply(msg)
    if reply:
        record = ctx.repository.db.ai_messages.get(f"{msg.chat.id}_{reply.id}")
        if record and record.handler in _BY_HANDLER and record.topic_id == topic_of(msg):
            return _BY_HANDLER[record.handler], msg.text
    return None


async def _history(ctx, name):
    reply = local_reply(ctx.message)
    if not reply:
        return []
    chat = ctx.message.chat.id
    mid, body = reply.id, reply.text
    turns = []
    try:
        async with asyncio.timeout(4):
            for _ in range(8):
                record = ctx.repository.db.ai_messages.get(f"{chat}_{mid}")
                if not record or record.handler != f"direct:{name}" or record.topic_id != topic_of(ctx.message):
                    break
                if body is None and ctx.client:
                    previous = await _get_message_by_id(ctx, chat, mid)
                    body = previous.message if previous and in_topic(ctx.message, previous) else None
                if not body:
                    break
                turns.append(("assistant", body.removeprefix(f"{name}: ")))
                if not ctx.client:
                    break
                source = await _get_message_by_id(ctx, chat, record.message_id)
                if not source or not source.message or not in_topic(ctx.message, source):
                    break
                turns.append(("user", MODEL_ADDRESS.sub("", source.message, count=1)))
                mid, body = _history_reply_id(source, chat), None
                if not mid:
                    break
    except Exception as exc:
        logger.warning("Partial model reply history: %s", type(exc).__name__)
    return list(reversed(turns))


async def _send(ctx, name, text):
    sent = await ctx.reply(text, markdown=False)
    await remember_ai_reply(ctx, sent, f"direct:{name}")


async def answer_model(ctx, target, question):
    name, model = target
    if not question:
        await _send(ctx, name, f"Что спросить у {name}?")
        return
    try:
        answer = await make_openrouter_query(
            ctx.user_id, model, [*await _history(ctx, name), ("user", question)],
            "Отвечай на языке пользователя, если он не попросил иначе.",
            timeout_seconds=90,
        )
        if not answer.strip():
            raise ValueError("Blank response")
    except Exception as exc:
        logger.warning("Direct request to %s failed: %s", model, type(exc).__name__)
        await _send(ctx, name, f"Не удалось получить ответ от {name}. Другим моделям вопрос не отправлял.")
        return

    text = f"{name}: {answer.strip()}"
    for start in range(0, len(text), 4000):
        await _send(ctx, name, text[start:start + 4000])
