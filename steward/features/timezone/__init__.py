from steward.features.timezone.service import (
    CITY_TIMEZONES as CITY_TIMEZONES,
    OFFSET_RE,
    LocalTime,
    time_by_city,
    time_by_offset,
    utc_now,
)
from steward.framework import Feature, FeatureContext, subcommand, text


def _display(value: LocalTime) -> text.Html:
    return text.join("🕐 ", text.bold(value.label), "\n", value.time, " (", value.offset, ")")


class TimezoneFeature(Feature):
    command = "timezone"
    description = "Время в часовых поясах"
    help_examples = [
        "«сколько времени в Москве» → /timezone москва",
        "«время UTC+5» → /timezone +5",
    ]

    @subcommand("", description="Текущее UTC")
    async def utc(self, ctx: FeatureContext):
        await ctx.reply(_display(utc_now()), html=True, markdown=False)

    @subcommand("<query:rest>", description="По смещению (+5) или городу", catchall=True)
    async def query(self, ctx: FeatureContext, query: str):
        q = query.strip()
        if OFFSET_RE.fullmatch(q):
            result = time_by_offset(q)
            if result is None:
                await ctx.reply("Некорректное смещение (от -12 до +14)")
                return
            await ctx.reply(_display(result))
            return
        result = time_by_city(q)
        if result is None:
            await ctx.reply(
                f"❌ Город «{q}» не найден.\n"
                "Попробуй название по-английски или укажи смещение, например +3",
                markdown=False,
            )
            return
        await ctx.reply(_display(result))
