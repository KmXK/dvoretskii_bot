from telegram import Update


class UnsupportedUpdateType(Exception):
    pass


def bot_usernames(bot) -> set[str]:
    profile = getattr(bot, "bot", None)
    active = getattr(profile, "active_usernames", None)
    if active is None:
        # PTB 22.8 keeps new Bot API fields in api_kwargs.
        active = getattr(profile, "api_kwargs", {}).get("active_usernames", ())
    return {name.lower() for name in (bot.username, *active) if isinstance(name, str) and name}


def matches_command(token: str, command: str, bot) -> bool:
    name, separator, target = token.lower().partition("@")
    return name == command and (not separator or target in bot_usernames(bot))


def get_message(update: Update):
    if update.message:
        return update.message
    elif update.edited_message:
        return update.edited_message
    elif update.callback_query:
        return update.callback_query.message
    raise UnsupportedUpdateType("Unsupported update type")


def local_reply(message):
    """Only use a reply as context inside its original conversation."""
    reply = message.reply_to_message
    if reply and (chat := getattr(reply, "chat", None)) and chat.id == message.chat.id:
        return reply
    return None


def _rich_text(value, separator=""):
    """Read visible text from Bot API blocks and Telethon page blocks, without media or metadata."""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return separator.join(_rich_text(part) for part in value)
    if not isinstance(value, dict):
        return ""
    if "cells" in value:
        cells = value["cells"]
        if cells and isinstance(cells[0], (list, tuple)):
            return "\n".join(_rich_text(row, " | ") for row in cells)
        return _rich_text(cells, " | ")
    for key in ("blocks", "rows", "items"):
        if value.get(key):
            return _rich_text(value[key], "\n")
    return _rich_text(value.get("text") or value.get("texts") or value.get("expression"))


def message_text(message):
    return message.text or message.caption or _rich_text(message.to_dict().get("rich_message"))


def history_text(message):
    if text := getattr(message, "raw_text", None):
        return text
    rich = getattr(message, "rich_message", None)
    return _rich_text(rich.to_dict()) if rich else ""


def get_from_user(update: Update):
    if update.message:
        return update.message.from_user
    elif update.edited_message:
        return update.edited_message.from_user
    elif update.callback_query:
        return update.callback_query.from_user
    elif update.message_reaction:
        return update.message_reaction.user
    raise UnsupportedUpdateType("Unsupported update type")


def split_long_message(text: str, max_length: int = 4096) -> list[str]:
    if len(text) <= max_length:
        return [text]
    
    chunks = []
    offset = 0
    
    while offset < len(text):
        chunk_end = offset + max_length
        
        if chunk_end >= len(text):
            chunks.append(text[offset:])
            break
        
        safe_break_pos = _find_safe_break_position(text, offset, chunk_end, max_length)
        
        if safe_break_pos > offset:
            chunks.append(text[offset:safe_break_pos])
            offset = safe_break_pos
        else:
            chunks.append(text[offset:chunk_end])
            offset = chunk_end
    
    return chunks


def is_valid_markdown(text: str) -> bool:
    code_block_count = text.count("```")
    return code_block_count % 2 == 0


def _find_safe_break_position(text: str, start: int, end: int, max_length: int) -> int:
    if end >= len(text):
        return end
    
    text_before_end = text[:end]
    code_block_count = text_before_end.count("```")
    in_code_block = code_block_count % 2 == 1
    
    if in_code_block:
        code_block_start = text.rfind("```", start, end)
        if code_block_start > start:
            return code_block_start
    
    for separator in ("\n\n", "\n", " "):
        pos = text.rfind(separator, start + max_length // 2, end)
        if pos != -1:
            return pos + len(separator)
    
    return end
