import json
import re

from telegram.constants import ParseMode

from steward.framework import text as tg_text


_REQUEST = re.compile(
    r"^\s*(?:/ai(?:@\w+)?\s+)?(?:пожалуйста[, ]+)?"
    r"(?:(?:можешь|можно)\s+(?:позвать|тегнуть|тэгнуть)|"
    r"позови|призови|тегни|тэгни|тегай)\s+(?!ли\b)\S",
    re.IGNORECASE,
)
_NO_NOTIFICATION = re.compile(
    r"\b(?:без\s+(?:пуш\w*|уведомлен\w*|тег\w*|тэг\w*)|"
    r"не\s+(?:тегай|тэгай|тегни|тэгни|пингуй|уведомляй|беспокой|зови)|"
    r"не\s+(?:надо|нужно)\s+(?:тегать|тэгать|пинговать|уведомлять|беспокоить|звать))\b",
    re.IGNORECASE,
)
_TARGET = re.compile(r"\[\[mention:([1-9][0-9]{0,5})\]\]")
_HANDLE = re.compile(r"(?<![\w@])@(?=[a-zA-Z0-9_])")

MENTION_HINT = (
    "Уведомляй только когда автор действительно хочет привлечь внимание участника "
    "сейчас. Упоминание имени, пример или цитата сами по себе не повод для уведомления. "
    "Если это просьба позвать и по списку и беседе однозначно "
    "понятно, кого зовут, верни первой строкой [[mention:N]], где N — номер из списка "
    "«Кого можно позвать». Со второй строки напиши сообщение для этого человека "
    "без @username. Если совпадения нет или их несколько, уточни, кого позвать, "
    "без строки [[mention:N]]."
)


def mention_candidates(context, request, handler_name):
    if handler_name != "ai" or context.message.chat.type not in ("group", "supergroup"):
        return []
    if not _REQUEST.match(request) or _NO_NOTIFICATION.search(request):
        return []
    return context.repository.users_in_chat(context.message.chat.id)


def mention_context(candidates):
    roster = [
        {"номер": number, "имя": user.first_name, "username": user.username, "стенд": user.stand_name}
        for number, user in enumerate(candidates, 1)
    ]
    return "Кого можно позвать, отдельная нумерация:\n" + json.dumps(roster, ensure_ascii=False)


async def send_mention_response(target, response, candidates):
    first, _, body = response.strip().partition("\n")
    match = _TARGET.fullmatch(first)
    if match is not None and (number := int(match[1])) <= len(candidates):
        user = candidates[number - 1]
        name = user.first_name or user.stand_name or user.username or "Участник"
        body = _TARGET.sub("", body).strip() or "тебя зовут."
        message = tg_text.join(
            tg_text.mention(user.id, name), ", ", _HANDLE.sub("@\u2060", body)[:3800]
        )
        return await target.reply_text(message, parse_mode=ParseMode.HTML, disable_notification=False)

    clarification = _TARGET.sub("", response).strip() if match is None else ""
    clarification = clarification or "Уточни, кого позвать."
    return await target.reply_text(_HANDLE.sub("@\u2060", clarification)[:4096])
