"""One JSON action per model turn, across providers and agents."""
import json


def parse_action(raw: str) -> tuple[str, dict]:
    text = raw.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text[3:-3].removeprefix("json").strip()
    try:
        action = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("Ожидается один объект JSON") from None
    if not isinstance(action, dict) or not isinstance(action.get("tool"), str):
        raise ValueError("Укажи название инструмента в поле tool")
    return action.pop("tool"), action
