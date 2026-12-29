import re


BUTLER_ADDRESS = re.compile(r"^\s*(?:уважаемый\s+)?дворецкий(?:[\s,.:;!?…—–-]+|$)", re.I)


def strip_mention(text, username):
    if not username:
        return text.strip()
    return re.sub(rf"(?<!\w)@{re.escape(username)}\b", "", text, flags=re.I).strip(" \t\r\n,:—")


def mention_question(ctx):
    msg = ctx.message
    if msg is None or msg is not ctx.update.message or msg.forward_origin or msg.sender_chat:
        return None
    text = msg.text or msg.caption or ""
    if ("@" not in text or text.startswith("/") or not msg.from_user or msg.from_user.is_bot
            or getattr(msg.via_bot, "is_bot", None) is True or getattr(ctx.tg_context, "alias_expanded", False) is True):
        return None
    entities = msg.entities if msg.text else msg.caption_entities
    parse = msg.parse_entity if msg.text else msg.parse_caption_entity
    for entity in entities or ():
        if entity.type == "mention" and parse(entity).lower() == f"@{ctx.bot.username}".lower():
            return strip_mention(text, ctx.bot.username)
    return None


def is_direct_request(message) -> bool:
    """Only original messages from a human in their own DM can omit the address."""
    author = message.from_user
    return bool(author and not author.is_bot and message.chat.id == author.id > 0
                and not message.forward_origin)


def is_original_request(ctx) -> bool:
    msg = ctx.message
    if (
        msg is not ctx.update.message or msg.forward_origin or msg.sender_chat
        or not msg.from_user or msg.from_user.is_bot
        or getattr(ctx.tg_context, "alias_expanded", False) is True
    ):
        return False
    entities = msg.entities if msg.text else msg.caption_entities
    return not any(e.type in ("blockquote", "expandable_blockquote", "code", "pre") for e in entities or ())


def starts_ai_dialogue(text: str, bot_username: str) -> bool:
    if BUTLER_ADDRESS.match(text):
        return True
    parts = text.split(maxsplit=1)
    return bool(parts and parts[0].lower() in ("/ai", f"/ai@{bot_username.lower()}"))
