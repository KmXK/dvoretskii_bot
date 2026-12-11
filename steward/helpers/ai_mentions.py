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
_TARGET = re.compile(r"\[\[mention:([1-9][0-9]{0,5})\|([^|\[\]\r\n]{1,60})\]\]")
_ADDRESS = re.compile(r"^([^,:\n]+)[,:]\s*")
_HANDLE = re.compile(r"(?<![\w@])@(?=[a-zA-Z0-9_])")

MENTION_HINT = (
    "Уведомляй только когда автор действительно хочет привлечь внимание участника "
    "сейчас. Упоминание имени, пример или цитата сами по себе не повод для уведомления. "
    "Если это просьба позвать и по списку и беседе однозначно "
    "понятно, кого зовут, верни первой строкой [[mention:N|Имя]], где N — номер из списка "
    "«Кого можно позвать», а Имя — обычное имя на языке беседы в именительном падеже. "
    "Например, для «позови Ваню» укажи «Ваня», для «позови меня» возьми имя автора "
    "последней реплики и напиши его на языке беседы. Со второй строки напиши, зачем "
    "его зовут или что просили передать. Имя уже будет в теге, поэтому не повторяй "
    "обращение в тексте. Если совпадения нет или их несколько, уточни, кого позвать, "
    "без первой строки с тегом."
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


def _without_address(body, *names):
    addresses = {name.strip().lstrip("@").casefold() for name in names if name}
    while (match := _ADDRESS.match(body)) and match[1].strip().lstrip("@").casefold() in addresses:
        body = body[match.end():]
    return "" if body.strip().lstrip("@").casefold() in addresses else body


async def send_mention_response(target, response, candidates):
    first, _, body = response.strip().partition("\n")
    match = _TARGET.fullmatch(first)
    if match is not None and (number := int(match[1])) <= len(candidates):
        user = candidates[number - 1]
        name = match[2].strip() or user.first_name or user.stand_name or "Участник"
        body = _without_address(
            _TARGET.sub("", body).strip(), name, user.first_name, user.stand_name, user.username
        ) or "тебя зовут."
        message = tg_text.join(
            tg_text.mention(user.id, name), ", ", _HANDLE.sub("@\u2060", body)[:3800]
        )
        return await target.reply_text(message, parse_mode=ParseMode.HTML, disable_notification=False)

    clarification = _TARGET.sub("", response).strip() if match is None else ""
    clarification = clarification or "Уточни, кого позвать."
    return await target.reply_text(_HANDLE.sub("@\u2060", clarification)[:4096])
