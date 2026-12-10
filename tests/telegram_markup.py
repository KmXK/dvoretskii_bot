"""Use Telegram's own offline entity parser. No client, token or network is needed."""
import json

from tdjson import td_execute


td_execute(b'{"@type":"setLogVerbosityLevel","new_verbosity_level":0}')


def visible_text(text: str, parse_mode: str | None) -> str:
    if not parse_mode:
        return text
    modes = {
        "html": {"@type": "textParseModeHTML"},
        "markdown": {"@type": "textParseModeMarkdown", "version": 1},
        "markdownv2": {"@type": "textParseModeMarkdown", "version": 2},
    }
    request = {"@type": "parseTextEntities", "text": text, "parse_mode": modes[parse_mode.lower()]}
    result = json.loads(td_execute(json.dumps(request).encode()))
    if result["@type"] == "error":
        raise ValueError(result["message"])
    return result["text"]
