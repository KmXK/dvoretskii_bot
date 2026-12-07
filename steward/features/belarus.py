from steward.framework import Button, Feature, FeatureContext, Keyboard, subcommand
from steward.helpers.webapp import get_webapp_deep_link


class BelarusFeature(Feature):
    command = "belarus"
    description = "Угадай Беларусь по панорамам"

    @subcommand("", description="Открыть игру дня")
    async def open_game(self, ctx: FeatureContext):
        url = get_webapp_deep_link(ctx.bot, "belarus")
        if not url:
            await ctx.reply("Ссылка на мини-приложение пока недоступна.")
            return
        await ctx.reply(
            "📍 Беларусь дня · Угадай три места по панорамам.",
            keyboard=Keyboard.row(Button("Играть в «Беларусь дня»", url=url)),
        )
