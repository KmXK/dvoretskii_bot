from pyrate_limiter import BucketFullException

from steward.framework import CommandInput, Feature, FeatureContext, collection, subcommand
from steward.helpers.duration import format_timedelta, parse_duration
from steward.helpers.limiter import Duration, check_limit
from steward.joke_checker import _track_sent, get_joke

_OFF_TOKENS = {"off", "stop", "cancel", "0", "выкл"}
_RATE_GLOBAL = "joke_now_global"
_RATE_USER = "joke_now_user"


class JokeFeature(Feature):
    command = "joke"
    description = "Анекдот при долгом молчании"
    help_examples = [
        "«присылать анекдот при молчании 12 часов» → /joke 12h",
        "«отправить анекдот сейчас» → /joke now",
        "«выключить» → /joke",
    ]

    joke_settings = collection("joke_settings")

    @subcommand("now", description="Отправить анекдот прямо сейчас")
    async def now(self, ctx: FeatureContext, _content: CommandInput):
        try:
            check_limit(_RATE_GLOBAL, 5, Duration.MINUTE)
            check_limit(_RATE_USER, 2, Duration.MINUTE, name=str(ctx.user_id))
        except BucketFullException:
            await ctx.reply("Подожди немного, слишком много запросов на анекдоты", markdown=False)
            return
        placeholder = await ctx.reply("Ищу анекдот…", markdown=False)
        db = ctx.repository.db
        sent_keys = set(db.joke_sent_post_ids.get(ctx.chat_id, []))
        last_channel = db.joke_last_channel.get(ctx.chat_id)
        result = await get_joke(sent_keys, last_channel)
        if result is None:
            if placeholder:
                await placeholder.edit_text("Не нашёл новых анекдотов, все уже были 😅")
            return
        channel, post_id, text = result
        key = f"{channel}:{post_id}"
        db.joke_sent_post_ids[ctx.chat_id] = _track_sent(
            db.joke_sent_post_ids.get(ctx.chat_id, []), key
        )
        db.joke_last_channel[ctx.chat_id] = channel
        await ctx.repository.save()
        if placeholder:
            await placeholder.edit_text(text)
        else:
            await ctx.reply(text, markdown=False)

    @subcommand("", description="Выключить автоматические анекдоты", chat_admin=True)
    async def off_default(self, ctx: FeatureContext, _content: CommandInput):
        await self._off(ctx)

    @subcommand("<arg:rest>", description="Включить при молчании N времени или выключить", catchall=True, chat_admin=True)
    async def toggle(self, ctx: FeatureContext, _content: CommandInput, arg: str):
        if arg.strip().lower() in _OFF_TOKENS:
            await self._off(ctx)
            return
        delta = parse_duration(arg.strip().lower())
        if delta is None:
            await ctx.reply(
                "Не получилось распознать время. Используй формат вида 10m, 2h30m, 12h."
            )
            return
        self.joke_settings.set(ctx.chat_id, delta)
        await self.joke_settings.save()
        await ctx.reply(
            f"Буду присылать анекдот, если в чате не было сообщений {format_timedelta(delta)}."
        )

    async def _off(self, ctx: FeatureContext):
        if self.joke_settings.pop(ctx.chat_id) is None:
            await ctx.reply("Автоматические анекдоты и так выключены")
            return
        await self.joke_settings.save()
        await ctx.reply("Автоматические анекдоты выключены")
