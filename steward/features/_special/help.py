from datetime import date, timedelta

from steward.features.catalog import ENTRIES, SECTIONS, WEB_GAMES
from steward.features.settings import SettingsFeature, service
from steward.framework import CommandInput, Button, Keyboard, Feature, FeatureContext, on_callback, on_init, subcommand, tool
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

    @property
    def _listed_handlers(self) -> list[Handler]:
        # The registry appends handlers after construction, including /help itself.
        return [h for h in self._handlers if h.listed_in_menu]

    @tool
    async def chat_features(self, ctx):
        """Какие функции и инструменты доступны автору в этом чате с учётом настроек и прав."""
        from steward.features.registry import CAPABILITY_LABELS, feature_group_primary, feature_slug

        result = {}
        for feature in self._listed_handlers:
            if not feature.capability or feature_group_primary(type(feature)) != type(feature):
                continue
            if not feature.available_to(ctx):
                continue
            entry = service.FEATURES.get(feature_slug(type(feature)))
            category = SECTIONS[entry.section] if entry else CAPABILITY_LABELS[feature.capability]
            name = feature.description or feature_slug(type(feature))
            result.setdefault(category, {})[name] = [
                t.name for t in feature._tools if not feature.excluded_from_ai_router and t.allowed(ctx)
            ]
        return result

    @tool
    async def command_help(self, ctx, command: str = ""):
        """Справка по команде или список доступных команд. Подскажи ручной вызов, если нужной операции нет."""
        if not command:
            return _build_overview(self._listed_handlers, ctx)
        handler = _find_handler(self._listed_handlers, command)
        if handler is None or not handler.available_to(ctx):
            return f"Команда {command!r} не найдена"
        return handler.help() or f"У команды {command!r} нет описания"

    def _catalog(self, ctx, *, include_disabled=False):
        repo = ctx.repository
        return self.catalog(
            service.cards(repo, ctx.chat_id, ctx.user_id), repo, ctx.user_id,
            repo.is_chat_admin(ctx.user_id, ctx.chat_id), include_disabled=include_disabled,
        )

    def catalog(self, items, repo, user_id, chat_admin, *, include_disabled=False):
        from steward.features.registry import feature_group_primary, feature_slug

        cards = {i["key"]: i for i in items}
        result = {}
        for handler in self._listed_handlers:
            if not isinstance(handler, Feature) or feature_group_primary(type(handler)) != type(handler):
                continue
            key = feature_slug(type(handler))
            admin_only = handler.only_for_admin or bool(handler._subcommands and all(s.admin for s in handler._subcommands))
            if admin_only and not repo.is_admin(user_id):
                continue
            if handler.only_for_chat_admin and not chat_admin:
                continue
            item = cards.get(key)
            if handler._subcommands and all(
                s.permission and not repo.has_permission(user_id, s.permission)
                for s in handler._subcommands
            ):
                continue
            if not item:
                if not handler.command or handler.capability:
                    continue
                section = "system" if admin_only else "base"
                item = dict(key=key, title=handler.description or handler.command, command=handler.command,
                            section=section, active=True, aliases=handler.aliases, description="", options={})
            if item["active"] or include_disabled:
                result[key] = (item, handler)
        return result

    async def _show(self, ctx, text, rows):
        send = ctx.edit if ctx.is_callback else ctx.reply
        await send(text, markdown=False, keyboard=Keyboard(rows))

    def _commands(self, items):
        rows = []
        for i in items:
            label = i["title"]
            if i["command"]:
                label = f"/{i['command']} · {label}"
            if not i["active"]:
                label = "⚪ " + label
            rows.append([self.cb("help:item").button(label, key=i["key"], page=0)])
        rows.append([self.cb("help:home").button("⏎ К разделам")])
        return rows

    @on_init
    async def record_releases(self):
        # The first rollout knows the existing catalog. Only later additions
        # without an explicit date use the day the bot first loaded their key.
        releases = self.repository.db.help_releases
        today = date.today().isoformat()
        baseline = not releases
        additions = {e.key: e.introduced for e in ENTRIES}
        additions.update({k: game.introduced for k, game in WEB_GAMES.items()})
        missing = {key: stamp or ("" if baseline else today)
                   for key, stamp in additions.items() if key not in releases}
        if missing:
            releases.update(missing)
            await self.repository.save()

    def _recent(self, ctx):
        stamps = ctx.repository.db.help_releases
        cutoff = (date.today() - timedelta(days=30)).isoformat()
        candidates = [i for i, _ in self._catalog(ctx, include_disabled=True).values()]
        for key, game in WEB_GAMES.items():
            candidates.append(dict(key=key, title=game.description.split(" — ")[0],
                                   description=game.description, active=True, game=True))
        items = [i for i in candidates if stamps.get(i["key"], "") >= cutoff]
        return sorted(items, key=lambda i: stamps[i["key"]], reverse=True)

    def _game_button(self, ctx, key):
        from steward.helpers.webapp import get_webapp_deep_link
        game = WEB_GAMES[key]
        title = game.description.split(" — ")[0]
        url = get_webapp_deep_link(ctx.bot, f"game_{key}")
        return Button(title, url=url) if url else self.cb("help:games").button(title)

    @on_callback("help:games")
    async def games(self, ctx):
        rows = [[self._game_button(ctx, key)] for key in WEB_GAMES]
        rows.append([self.cb("help:home").button("⏎ К разделам")])
        await self._show(ctx, "Игры в мини-приложении · /app", rows)

    @on_callback("help:new", schema="<page:int>")
    async def recent(self, ctx, page):
        recent = self._recent(ctx)
        if not recent:
            return await self.overview(ctx)
        last = (len(recent) - 1) // 5
        page = min(max(page, 0), last)
        rows = []
        lines = ["Что нового за 30 дней"]
        for item in recent[page * 5:page * 5 + 5]:
            key = item["key"]
            stamp = date.fromisoformat(ctx.repository.db.help_releases[key])
            description = item["description"] or item["title"]
            if item.get("command"):
                description = f"/{item['command']} · {description}"
            status = "" if item["active"] else " · выключено в чате"
            lines.append(f"{stamp:%d.%m} · {description}{status}")
            if item.get("game"):
                rows.append([self._game_button(ctx, key)])
            else:
                rows.append([self.cb("help:item").button(item["title"], key=key, page=0)])
        if last:
            rows.append([self.cb("help:new").button(label, page=n)
                         for label, n in (("‹ Новее", page - 1), ("Раньше ›", page + 1)) if 0 <= n <= last])
        rows.append([self.cb("help:home").button("⏎ К разделам")])
        await self._show(ctx, "\n\n".join(lines), rows)

    @subcommand("", description="Разделы справки")
    async def overview_command(self, ctx: FeatureContext, _content: CommandInput):
        await self.overview(ctx)

    @on_callback("help:home")
    async def overview(self, ctx: FeatureContext):
        groups = {"base": "Основные команды", **SECTIONS}
        available = self._catalog(ctx)
        recent = self._recent(ctx)
        rows = []
        text = "Справка"
        if recent:
            text += "\n\nНовое за месяц\n" + "\n".join("• " + i["title"] for i in recent[:3])
            rows.append([self.cb("help:new").button(f"✨ Что нового · {len(recent)}", page=0)])
        sections = []
        for name, title in groups.items():
            count = sum(i["section"] == name for i, _ in available.values())
            if count:
                sections.append(self.cb("help:section").button(f"{title} · {count}", section=name))
        rows.extend(sections[i:i + 2] for i in range(0, len(sections), 2))
        rows.append([self.cb("help:games").button("🎲 Игры в мини-приложении")])
        rows.append([SettingsFeature().button("⚙️ Настройки чата", "root", chat_id=ctx.chat_id)])
        await self._show(ctx, text, rows)

    @on_callback("help:section", schema="<section:str>")
    async def section(self, ctx, section):
        items = [i for i, _ in self._catalog(ctx).values() if i["section"] == section]
        if not items:
            return await self.overview(ctx)
        await self._show(ctx, SECTIONS.get(section, "Основные команды"), self._commands(items))

    @subcommand("<command:rest>", description="Поиск по команде или описанию")
    async def lookup(self, ctx, _content: CommandInput, command: str):
        query = command.strip().split("@", 1)[0].casefold()
        items = [i for i, _ in self._catalog(ctx, include_disabled=True).values()]
        found = service.find_cards(items, query)
        if len(found) == 1:
            return await self.item(ctx, found[0]["key"], 0)
        rows = self._commands(found)
        await self._show(ctx, f"Найдено функций: {len(found)}" if found else "Ничего не найдено", rows)

    @on_callback("help:item", schema="<key:str>|<page:int>")
    async def item(self, ctx, key, page):
        match = self._catalog(ctx, include_disabled=True).get(key)
        if not match:
            return await self.overview(ctx)
        item, handler = match
        if not item["active"]:
            pages = [item["title"] + "\n\nФункция выключена в этом чате."]
        else:
            pages = service.usage_pages(handler, ctx.repository, ctx.chat_id, ctx.user_id, item["description"])
        page = min(max(0, page), len(pages) - 1)
        rows = []
        if len(pages) > 1:
            rows.append([self.cb("help:item").button(label, key=key, page=n)
                         for label, n in (("‹ Назад", page - 1), ("Далее ›", page + 1)) if 0 <= n < len(pages)])
        if key in service.FEATURES:
            rows.append([SettingsFeature().button("⚙️ Настройки функции", "card", key=key, origin="help")])
        elif key == "settings":
            rows.append([SettingsFeature().button("⚙️ Настройки", "root", chat_id=ctx.chat_id)])
        if any(i["key"] == key for i in self._recent(ctx)):
            rows.append([self.cb("help:new").button("✨ Что нового", page=0)])
        if item["active"]:
            rows.append([self.cb("help:section").button("⏎ К командам", section=item["section"])])
        else:
            rows.append([self.cb("help:home").button("⏎ К разделам")])
        suffix = f"\n\n{page + 1} из {len(pages)}" if len(pages) > 1 else ""
        await self._show(ctx, pages[page] + suffix, rows)
