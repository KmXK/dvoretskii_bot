from steward.framework import Feature, FeatureContext, on_message
from steward.helpers.ai_context import (
    execute_ai_request,
    execute_ai_request_streaming,
    get_ai_handler,
    get_ai_quick_handler,
    get_ai_stream_handler,
)


class AiRelatedFeature(Feature):
    """Продолжает цепочку ответов на сообщение AI через исходный обработчик."""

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
        ai_message = ctx.repository.db.ai_messages[key]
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
