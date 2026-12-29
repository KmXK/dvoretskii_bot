from typing import ClassVar

from steward.features._persona import AiPersonaFeature
from steward.helpers.ai import Model, get_prompt, make_text_query, make_text_stream


class AliceFeature(AiPersonaFeature):
    command = "alice"
    description = "Поговорить с Алисой"
    help_examples = [
        "/alice — позвать Алису",
        "Алиса, почему небо голубое?",
        "Яндекс, что приготовить на ужин?",
    ]

    persona_name: ClassVar[str] = "alice"
    system_prompt = get_prompt("alice")
    aliases_in_chat: ClassVar[tuple[str, ...]] = ("алиса", "яндекс")
    greeting = "Я здесь. Слушаю!"
    rate_limited_message = "Секундочку, я за тобой не успеваю."

    async def _call(self, user_id, messages):
        return await make_text_query(user_id, Model.SMART, messages, self.system_prompt)

    async def _stream(self, user_id, messages):
        return await make_text_stream(user_id, Model.SMART, messages, self.system_prompt)

    async def _quick_call(self, prompt):
        return await make_text_query(0, Model.FAST, [("user", prompt)], "")
