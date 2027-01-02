from steward.framework import CommandInput, Feature, FeatureContext, ask_message, subcommand, wizard
from steward.helpers.tg_update_helpers import get_message


class MessageInfoFeature(Feature):
    command = "debug_msg"
    description = "Дебаг-инфо о сообщении"

    @subcommand(comment=True, description="Показать данные вложения или сообщения в ответе")
    async def start(self, ctx: FeatureContext, content: CommandInput):
        source = content.current if content.current.attachments else content.reply
        if source:
            await self.on_done(ctx, source.message)
        else:
            await self.start_wizard("debug_msg:run", ctx)

    @wizard(
        "debug_msg:run",
        ask_message(
            "msg",
            "Пришли мне сообщение, чтобы увидеть дебаг инфу",
            filter=lambda m: m is not None,
            error="Некорректное сообщение, попробуй другое",
        ),
    )
    async def on_done(self, ctx: FeatureContext, msg):
        message = get_message(ctx.update)
        await message.chat.send_message(f"```\n{str(msg)}```", parse_mode="markdown")
