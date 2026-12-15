import re


BUTLER_ADDRESS = re.compile(r"^\s*(?:уважаемый\s+)?дворецкий(?:[\s,.:;!?…—–-]+|$)", re.I)


def is_direct_request(message) -> bool:
    """Only original messages from a human in their own DM can omit the address."""
    author = message.from_user
    return bool(author and not author.is_bot and message.chat.id == author.id > 0
                and not message.forward_origin)


def starts_ai_dialogue(text: str, bot_username: str) -> bool:
    if BUTLER_ADDRESS.match(text):
        return True
    parts = text.split(maxsplit=1)
    return bool(parts and parts[0].lower() in ("/ai", f"/ai@{bot_username.lower()}"))
