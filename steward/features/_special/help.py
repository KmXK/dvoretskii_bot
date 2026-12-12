from steward.framework import Feature, FeatureContext, subcommand, tool
from steward.handlers.handler import Handler


def _compact_line(handler: Handler) -> str | None:
    if hasattr(handler, "help_compact"):
        line = handler.help_compact()
        if line is not None:
            return line
    return _legacy_first_line(handler)


def _legacy_first_line(handler: Handler) -> str | None:
    msg = handler.help() if handler.help else None
    if not msg:
        return None
    return msg.split("\n", 1)[0]


def _build_overview(handlers: list[Handler], ctx: FeatureContext) -> str:
    entries = [line for h in handlers if h.available_to(ctx) and (line := _compact_line(h))]
    entries.sort()
    if not entries:
        return "Список команд пуст"
    return "\n".join([
        "Список команд:",
        "",
        *entries,
        "",
        "Подробности по команде: /help <команда>",
    ])


def _find_handler(handlers: list[Handler], command: str) -> Handler | None:
    normalized = command.lstrip("/").split("@", 1)[0].lower()
    if not normalized:
        return None
    for handler in handlers:
        names = []
        if hasattr(handler, "get_command_with_aliases"):
            names = handler.get_command_with_aliases()
        elif getattr(handler, "command", None):
            names = [handler.command]
        for name in names:
            if name and name.lower() == normalized:
                return handler
    return None


class HelpFeature(Feature):
    command = "help"
    description = "Показать список команд"
    help_examples = [
        "«какие команды есть» → /help",
        "«помощь» → /help",
        "«подробнее про /remind» → /help remind",
    ]

    def __init__(self, handlers: list[Handler]):
        super().__init__()
        self._handlers = handlers

    @tool(data="chat")
    async def command_help(self, ctx, command: str = ""):
        """Справка по команде или список доступных команд. Подскажи ручной вызов, если нужной операции нет."""
        if not command:
            return _build_overview(self._handlers, ctx)
        handler = _find_handler(self._handlers, command)
        if handler is None or not handler.available_to(ctx):
            return f"Команда {command!r} не найдена"
        return handler.help() or f"У команды {command!r} нет описания"

    @subcommand("", description="Список всех команд")
    @subcommand("<command:str>", description="Подробно про конкретную команду")
    async def overview(self, ctx: FeatureContext, command: str = ""):
        await ctx.reply(await self.command_help(ctx, command), markdown=False)
