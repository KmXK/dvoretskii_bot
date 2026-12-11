import re


BUTLER_ADDRESS = re.compile(r"^\s*дворецкий(?:[\s,.:;!?…—–-]+|$)", re.I)


def starts_ai_dialogue(text: str, bot_username: str) -> bool:
    if BUTLER_ADDRESS.match(text):
        return True
    parts = text.split(maxsplit=1)
    return bool(parts and parts[0].lower() in ("/ai", f"/ai@{bot_username.lower()}"))
