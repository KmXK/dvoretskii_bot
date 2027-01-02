from steward.framework import CommandInput, Button, Feature, FeatureContext, Keyboard, subcommand
from steward.helpers.webapp import get_webapp_deep_link


class PetsFeature(Feature):
    command = "pets"
    description = "Чистые лапки — уход за питомцами"

    @subcommand("", description="Открыть домик")
    async def open_home(self, ctx: FeatureContext, _content: CommandInput):
        url = get_webapp_deep_link(ctx.bot, "pets")
        if not url:
            await ctx.reply("Ссылка на мини-приложение пока недоступна.")
            return
        await ctx.reply("🐾 Чистые лапки", keyboard=Keyboard.row(Button("В домик", url=url)))
