from typing import ClassVar

from steward.features._persona import AiPersonaFeature
from steward.helpers.ai import PASHA_PROMPT
from steward.helpers.limiter import Duration


class PashaFeature(AiPersonaFeature):
    command = "pasha"
    description = "Диалог с Пашей"
    help_examples = [
        "/pasha — позвать Пашу",
        "/pasha как дела? — одна реплика",
        "пашок, что думаешь? — обращение прямо в чате",
    ]

    persona_name: ClassVar[str] = "pasha"
    system_prompt = PASHA_PROMPT
    aliases_in_chat: ClassVar[tuple[str, ...]] = ("пашка", "паша", "пашок", "пп")
    greeting: ClassVar[str | None] = "Слушаю..."
    rate_limit: ClassVar[int] = 7
    rate_window: ClassVar[int] = 20 * Duration.SECOND
