from steward.features._persona import strip_trigger
from steward.features.diana import DianaFeature
from steward.features.pasha import PashaFeature
from steward.framework import Feature, FeatureContext, on_message
from steward.helpers.ai_address import BUTLER_ADDRESS
from steward.helpers.ai_context import (
    execute_ai_request,
    execute_ai_request_streaming,
    get_ai_handler,
    get_ai_quick_handler,
    get_ai_stream_handler,
    is_dialogue_reply,
)


class AiRelatedFeature(Feature):
    """Продолжает цепочку ответов на сообщение AI через исходный обработчик."""

    agent = None

    @on_message
    async def reply_thread(self, ctx: FeatureContext) -> bool:
        if (
            ctx.message is None
            or not ctx.message.text
            or not ctx.message.reply_to_message
        ):
            return False
        # Slash commands win over AI continuation — e.g. replying with
        # /make_news to a message the user previously chatted with AI about
        # must dispatch to the command, not feed the text back to the LLM.
        if ctx.message.text.lstrip().startswith("/"):
            return False
        key = f"{ctx.message.chat.id}_{ctx.message.reply_to_message.id}"
        if key not in ctx.repository.db.ai_messages:
            return False
        # An explicit address starts a new conversation, including a change of persona.
        aliases = PashaFeature.aliases_in_chat + DianaFeature.aliases_in_chat
        if BUTLER_ADDRESS.match(ctx.message.text) or strip_trigger(ctx.message.text, aliases) is not None:
            return False
        ai_message = ctx.repository.db.ai_messages[key]
        if ai_message.handler == "diana" and not ctx.repository.is_capability_enabled(ctx.chat_id, DianaFeature):
            return False
        if not await is_dialogue_reply(ctx, ai_message):
            return False
        if ai_message.handler == "ai" and self.agent and await self.agent.respond(ctx, ctx.message.text):
            return True
        stream_call = get_ai_stream_handler(ai_message.handler)
        if stream_call:
            quick_call = get_ai_quick_handler(ai_message.handler)
            await execute_ai_request_streaming(
                ctx,
                ctx.message.text,
                stream_call,
                ai_message.handler,
                quick_call=quick_call,
            )
            return True
        ai_call = get_ai_handler(ai_message.handler)
        if not ai_call:
            return False
        await execute_ai_request(ctx, ctx.message.text, ai_call, ai_message.handler)
        return True
