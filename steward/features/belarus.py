from steward.belarus.service import game_for
from steward.framework import CommandInput, Button, Feature, FeatureContext, Keyboard, subcommand
from steward.helpers.webapp import get_webapp_deep_link


class BelarusFeature(Feature):
    command = "belarus"
    description = "Угадай Беларусь по панорамам"

    @subcommand("", description="Открыть игру дня")
    async def open_game(self, ctx: FeatureContext, _content: CommandInput):
        url = get_webapp_deep_link(ctx.bot, "belarus")
        if not url:
            await ctx.reply("Ссылка на мини-приложение пока недоступна.")
            return
        await ctx.reply(
            "📍 Беларусь дня · Угадай три места по панорамам.",
            keyboard=Keyboard.row(Button("Играть в «Беларусь дня»", url=url)),
        )

    @subcommand("duel", description="Пригласить соперника в дуэль в этом чате")
    async def invite(self, ctx: FeatureContext, _content: CommandInput):
        mid, _ = await game_for(ctx.repository).open_match(ctx.repository, "duel", ctx.user_id)
        url = get_webapp_deep_link(ctx.bot, "duel_" + mid)
        if not url:
            await ctx.reply("Ссылка на мини-приложение пока недоступна.")
            return
        await ctx.reply(
            "📍 Дуэль по Беларуси! Заходите вдвоём. У каждого 6 000 здоровья и до минуты на раунд. Победитель получит 50 🐵.",
            keyboard=Keyboard.row(Button("Открыть дуэль", url=url)),
        )
