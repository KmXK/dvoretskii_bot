from dataclasses import asdict

from steward.features.timezone.service import (
    CITY_TIMEZONES as CITY_TIMEZONES,
    UnknownCity,
    lookup_time,
)
from steward.framework import CommandInput, Feature, FeatureContext, subcommand, text, tool


class TimezoneFeature(Feature):
    command = "timezone"
    description = "Время в часовых поясах"
    help_examples = [
        "«сколько времени в Москве» → /timezone москва",
        "«время UTC+5» → /timezone +5",
    ]

    @tool
    async def local_time(self, ctx: FeatureContext, query: str = ""):
        """Текущие дата и время по названию города или смещению (+5:30). Без параметров — UTC."""
        return asdict(lookup_time(query))

    @subcommand("", description="Текущее UTC")
    @subcommand("<query:rest>", description="По смещению (+5) или городу", catchall=True)
    async def query(self, ctx: FeatureContext, _content: CommandInput, query: str = ""):
        try:
            value = lookup_time(query)
        except UnknownCity as exc:
            await ctx.reply(f"❌ {exc}.\nПопробуй название по-английски или укажи смещение, например +3", markdown=False)
        except ValueError as exc:
            await ctx.reply(str(exc), markdown=False)
        else:
            await ctx.reply(text.join("🕐 ", text.bold(value.label), "\n", value.time, " (", value.offset, ")"))
