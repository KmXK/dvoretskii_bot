import re

from steward.features.exchange_rates.service import convert_amount
from steward.framework import CommandInput, Feature, FeatureContext, subcommand, tool
from steward.helpers.limiter import Duration, check_limit


_PATTERN = re.compile(
    r"((?P<amount>[0-9]+(\.[0-9]+)?) )?((?P<from_currency>[a-zA-Z]+) )?(?P<to_currency>[a-zA-Z]+)"
)


class ExchangeRateFeature(Feature):
    command = "exchange"
    description = "Конвертация валют"
    help_examples = [
        "«сколько 200 долларов в рублях» → /exchange 200 USD RUB",
        "«курс евро» → /exchange EUR",
        "«100 евро в долларах» → /exchange 100 EUR USD",
        "«курс биткоина в долларах» → /exchange BTC USD",
    ]

    @tool(status="Проверяю курс валют…")
    async def convert_currency(self, ctx: FeatureContext, to_currency: str, from_currency: str = "BYN", amount: float = 1.0):
        """Пересчитать сумму из from_currency в to_currency по текущему курсу. Используй коды BYN, USD, EUR, BTC и т. п."""
        check_limit(self, 10, Duration.MINUTE, name=str(ctx.user_id))
        return await convert_amount(from_currency, to_currency, amount)

    @subcommand(_PATTERN, description="[<сумма>] [<из>] <в>")
    async def convert(self, ctx: FeatureContext, _content: CommandInput, to_currency: str, from_currency: str = "BYN", amount: str = "1"):
        try:
            data = await self.convert_currency(ctx, to_currency, from_currency, float(amount))
        except ValueError as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        await ctx.reply(f"{data['amount']} {data['from']} = {data['result']} {data['to']}")
