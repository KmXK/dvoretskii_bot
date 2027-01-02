from steward.features.catalog import SECTIONS
from steward.features.settings import curse_options, service
from steward.data.models.role import Role, UserRole
from steward.helpers.webapp import get_webapp_deep_link
from steward.framework import text as tg
from steward.framework import (
    CommandInput,
    Button,
    Feature,
    FeatureContext,
    Keyboard,
    ask,
    collection,
    on_callback,
    paginated,
    subcommand,
    wizard,
)



class SettingsFeature(Feature):
    command = "settings"
    description = "Настройки бота для этого чата"
    excluded_from_ai_router = True

    chat_settings_col = collection("chat_settings")
    roles_col = collection("roles")
    user_roles_col = collection("user_roles")

    # ── Permissions catalogue ────────────────────────────────────────────────

    def known_permissions(self) -> list[str]:
        seen: set[str] = set()
        for h in getattr(self, "_all_handlers", []) or []:
            for sub in getattr(h, "_subcommands", []) or []:
                if sub.permission:
                    seen.add(sub.permission)
        return sorted(seen)

    def button(self, label, action, **kwargs):
        return Button(label, callback_data=self._cb(action, **kwargs))

    def _root_button(self, ctx):
        return self.button("⏎ Назад", "root", chat_id=ctx.chat_id)

    def _items(self, ctx):
        return list(service.cards(ctx.repository, ctx.chat_id, ctx.user_id))

    def _item(self, ctx, key):
        return next((item for item in self._items(ctx) if item["key"] == key), None)

    async def _show(self, ctx, text, rows):
        send = ctx.edit if ctx.is_callback else ctx.reply
        await send(text, keyboard=Keyboard(rows), markdown=False)

    @subcommand("", description="Настройки этого чата")
    async def open_command(self, ctx: FeatureContext, _content: CommandInput):
        await self.open_(ctx)

    async def open_(self, ctx: FeatureContext):
        chat = ctx.update.effective_chat
        name = "Личный чат" if chat.id > 0 else chat.title or chat.username or str(chat.id)
        items = [i for i in self._items(ctx) if i["section"] != "system"]
        count = sum(i["active"] for i in items)
        text = tg.join("⚙️ ", tg.bold("Настройки"), " · ", name, f"\nВключено {count} из {len(items)} функций")
        rows = [
            [self.button("🔍 Найти функцию", "search")],
            [self.button("📦 Функции чата", "caps_tab", chat_id=chat.id)],
            [self.button("⚡ Автоматические действия", "section", name="auto")],
            [self.button("👤 Личные настройки", "notify_tab")],
        ]
        if url := get_webapp_deep_link(ctx.bot, f"settings_{chat.id}"):
            rows.insert(0, [Button("⚙️ Открыть в виджете", url=url)])
        if chat.id < 0 and self._can_manage_chat(ctx, chat.id):
            rows.append([self.button("👥 Управление доступом", "admins_tab", chat_id=chat.id)])
        if ctx.repository.is_admin(ctx.user_id):
            rows.append([self.button("🔐 Администрирование бота", "section", name="system")])
        await self._show(ctx, text, rows)

    @on_callback("settings:root", schema="<chat_id:int>")
    async def cb_root(self, ctx, chat_id):
        await self.open_(ctx)

    @on_callback("settings:search", schema="")
    async def cb_search(self, ctx):
        await self.start_wizard("find_setting", ctx)

    @wizard("find_setting", ask("query", "Название, команда или часть описания?"))
    async def find_setting_done(self, ctx, query: str):
        await self.search(ctx, query)

    @subcommand("<query:rest>", description="Поиск по названию, команде или описанию")
    async def search_command(self, ctx: FeatureContext, _content: CommandInput, query: str):
        await self.search(ctx, query)

    async def search(self, ctx, query: str):
        items = service.find_cards(self._items(ctx), query)
        if len(items) == 1:
            return await self.cb_card(ctx, items[0]["key"], "direct")
        rows = [[self._card_button(item, "direct")] for item in items]
        rows.extend([[self.button("🔍 Искать ещё", "search")], [self._root_button(ctx)]])
        await self._show(ctx, f"Найдено функций: {len(items)}" if items else "Ничего не найдено", rows)

    @on_callback("settings:caps_tab", schema="<chat_id:int>")
    async def cb_caps_tab(self, ctx, chat_id):
        items = self._items(ctx)
        rows = []
        for name, title in SECTIONS.items():
            group = [i for i in items if i["section"] == name]
            if not group or name == "system":
                continue
            count = sum(i["active"] for i in group)
            rows.append([self.button(f"{title} · {count}/{len(group)}", "section", name=name)])
        rows.append([self._root_button(ctx)])
        await self._show(ctx, tg.join("📦 ", tg.bold("Функции чата")), rows)

    def _card_button(self, item, origin):
        auto = origin == "auto"
        active = item["running" if auto else "active"]
        label = ("🟢 " if active else "⚪ ") + item["title"]
        if auto and item["summary"]:
            label += " · " + item["summary"]
        elif item["options"]:
            label += " ⚙"
        return self.button(label, "card", key=item["key"], origin=origin)

    @on_callback("settings:section", schema="<name:str>")
    async def cb_section(self, ctx, name):
        if name != "auto" and name not in SECTIONS:
            return await ctx.toast("Раздел не найден")
        if name == "system" and not ctx.repository.is_admin(ctx.user_id):
            return await ctx.toast("Только администратор бота")
        auto = name == "auto"
        items = [i for i in self._items(ctx) if (i["automatic"] if auto else i["section"] == name)]
        title = "Автоматические действия" if auto else SECTIONS[name]
        rows = [[self._card_button(i, name)] for i in items]
        if name == "system":
            rows.append([self.button("Роли и права", "roles_tab")])
        elif not auto and self._can_manage_chat(ctx, ctx.chat_id):
            rows.append([self.button("Включить все", "bulk", name=name, value=1),
                         self.button("Выключить все", "bulk", name=name, value=0)])
        rows.append([self._root_button(ctx) if auto or name == "system"
                     else self.button("⏎ Назад", "caps_tab", chat_id=ctx.chat_id)])
        notice = "\nФункции 18+ включаются отдельно." if any(i["confirm"] for i in items) else ""
        await self._show(ctx, tg.join(tg.bold(title), notice), rows)

    @on_callback("settings:bulk", schema="<name:str>|<value:int>")
    async def cb_bulk(self, ctx, name, value):
        if not self._can_manage_chat(ctx, ctx.chat_id) or name not in SECTIONS or name == "system":
            return await ctx.toast("Нет доступа")
        service.change_group(ctx.repository, ctx.chat_id, name, bool(value))
        await ctx.repository.save()
        await self.cb_section(ctx, name)

    @on_callback("settings:card", schema="<key:str>|<origin:str>")
    async def cb_card(self, ctx, key, origin):
        item = self._item(ctx, key)
        if not item:
            return await ctx.toast("Функция недоступна")
        active = item["active"]
        can_edit = self._can_manage_chat(ctx, ctx.chat_id)
        title = item["title"] + (f"  /{item['command']}" if item["command"] else "")
        lines = [tg.bold(title), item["description"], "", "🟢 Включено" if active else "⚪ Выключено",
                 "Доступ · " + item["access"]]
        if item["summary"] and key not in ("joke", "curse"):
            lines.append(item["summary"])
        if not active and any(o["kind"] in ("switch", "interval") for o in item["options"].values()):
            lines.append("Сохранённые параметры начнут действовать после включения.")
        if not can_edit:
            lines.append("Изменения доступны администраторам чата.")
        if item["confirm"] and not active:
            lines.append(item["confirm"])
        rows = []
        for opt, info in item["options"].items():
            label = info["label"]
            if info["kind"] in ("switch", "link", "interval"):
                label += " · " + (info.get("summary") or ("Вкл" if info["value"] else "Выкл"))
            if info["kind"] == "personal":
                label += " · личное"
            if info.get("hint"):
                lines.append(info["hint"])
            if info["kind"] in ("switch", "interval") and not can_edit:
                lines.append(label)
            else:
                rows.append([self.button(label + " ›", "option", key=key, opt=opt, origin=origin)])
        rows.append([self.button("📖 Как пользоваться", "usage", key=key, origin=origin)])
        if can_edit:
            rows.append([self.button("Выключить" if active else "Включить", "set", key=key,
                                     mode="off" if active else "on", origin=origin)])
        if origin == "help":
            from steward.features._special.help import HelpFeature
            rows.append([HelpFeature([]).cb("help:item").button("⏎ К справке", key=key, page=0)])
        elif origin == "direct":
            rows.append([self._root_button(ctx)])
        else:
            rows.append([self.button("⏎ Назад", "section", name=origin)])
        await self._show(ctx, tg.join(*lines, sep="\n"), rows)

    @on_callback("settings:set", schema="<key:str>|<mode:literal[on|off|confirm]>|<origin:str>")
    async def cb_set(self, ctx, key, mode, origin):
        item = self._item(ctx, key)
        if not item or not self._can_manage_chat(ctx, ctx.chat_id):
            return await ctx.toast("Только администратор чата")
        if mode == "on" and item["confirm"]:
            return await self._show(ctx, item["confirm"], [
                [self.button("Подтверждаю включение", "set", key=key, mode="confirm", origin=origin)],
                [self.button("Отмена", "card", key=key, origin=origin)]])
        service.change_feature(ctx.repository, ctx.chat_id, key, mode != "off", confirmed=mode == "confirm",
                               global_admin=ctx.repository.is_admin(ctx.user_id))
        await ctx.repository.save()
        await self.cb_card(ctx, key, origin)

    @on_callback("settings:usage", schema="<key:str>|<origin:str>")
    async def cb_usage(self, ctx, key, origin):
        await self.cb_guide(ctx, key, origin, 0)

    @on_callback("settings:guide", schema="<key:str>|<origin:str>|<page:int>")
    async def cb_guide(self, ctx, key, origin, page):
        from steward.features.registry import feature_class
        item = self._item(ctx, key)
        if not item:
            return await ctx.toast("Функция недоступна")
        pages = service.usage_pages(feature_class(key)(), ctx.repository, ctx.chat_id, ctx.user_id, item["description"])
        page = min(max(0, page), len(pages) - 1)
        rows = [[self.button(label, "guide", key=key, origin=origin, page=n)
                 for label, n in (("‹ Ранее", page - 1), ("Далее ›", page + 1)) if 0 <= n < len(pages)]] if len(pages) > 1 else []
        rows.append([self.button("⏎ Назад", "card", key=key, origin=origin)])
        await self._show(ctx, pages[page], rows)

    @on_callback("settings:option", schema="<key:str>|<opt:str>|<origin:str>")
    async def cb_option(self, ctx, key, opt, origin):
        item = self._item(ctx, key)
        if not item or opt not in item["options"]:
            return await ctx.toast("Настройка недоступна")
        info = item["options"][opt]
        if info["kind"] == "link":
            return await self.cb_card(ctx, opt, origin)
        if info["kind"] == "personal":
            return await self.cb_notify_tab(ctx)
        if info["kind"] == "command":
            return await self.cb_detail(ctx, key, opt, origin, 0)
        if not self._can_manage_chat(ctx, ctx.chat_id):
            return await ctx.toast("Только администратор чата")
        if opt == "interval":
            back = self.button("⏎ Назад", "card", key=key, origin=origin)
            choices = [self.button(f"{h} ч", "interval", hours=h, origin=origin) for h in (1, 3, 6, 12, 24, 48)]
            return await self._show(ctx, "Анекдот после тишины · " + info["summary"], [
                choices[:3], choices[3:], [self.button("Свой интервал", "custom", origin=origin)],
                [self.button("Выключить отправку", "interval", hours=0, origin=origin)], [back]])
        service.change_option(ctx.repository, ctx.chat_id, key, opt, not info["value"])
        await ctx.repository.save()
        await self.cb_card(ctx, key, origin)

    @on_callback("settings:detail", schema="<key:str>|<opt:str>|<origin:str>|<page:int>")
    async def cb_detail(self, ctx, key, opt, origin, page):
        from steward.helpers.tg_update_helpers import split_long_message
        item = self._item(ctx, key)
        if not item or item["options"].get(opt, {}).get("kind") != "command":
            return await ctx.toast("Настройка недоступна")
        if not item["active"]:
            return await ctx.toast("Сначала нужно включить функцию")
        pages = split_long_message(service.option_detail(ctx.repository, ctx.chat_id, opt, ctx.user_id), 3200)
        page = min(max(0, page), len(pages) - 1)
        rows = []
        if len(pages) > 1:
            rows.append([self.button(label, "detail", key=key, opt=opt, origin=origin, page=n)
                         for label, n in (("‹ Ранее", page - 1), ("Далее ›", page + 1)) if 0 <= n < len(pages)])
        if key == "curse" and self._can_manage_chat(ctx, ctx.chat_id):
            for op, (label, _) in curse_options.controls(ctx.repository, ctx.user_id, opt).items():
                rows.append([self.button(label, "shared", opt=opt, op=op, origin=origin)])
        rows.append([self.button("⏎ Назад", "card", key=key, origin=origin)])
        await self._show(ctx, pages[page], rows)

    @on_callback("settings:shared", schema="<opt:str>|<op:str>|<origin:str>")
    async def cb_shared(self, ctx, opt, op, origin):
        controls = curse_options.controls(ctx.repository, ctx.user_id, opt)
        if not self._can_manage_chat(ctx, ctx.chat_id) or op not in controls:
            return await ctx.toast("Нет доступа")
        await self.start_wizard("shared", ctx, opt=opt, op=op, origin=origin)

    @wizard("shared", ask("raw", lambda state: "Изменение затронет все чаты. " +
                           curse_options.ACTIONS[state["opt"]][state["op"]][1]))
    async def shared_done(self, ctx, opt, op, origin, raw):
        if not self._can_manage_chat(ctx, ctx.chat_id):
            return await ctx.reply("Нет доступа")
        try:
            curse_options.apply(ctx.repository, ctx.user_id, ctx.chat_id, opt, op, raw)
        except (ValueError, PermissionError) as exc:
            return await ctx.reply(str(exc), markdown=False)
        await ctx.repository.save()
        await self.cb_detail(ctx, "curse", opt, origin, 0)

    @on_callback("settings:interval", schema="<hours:int>|<origin:str>")
    async def cb_interval(self, ctx, hours, origin):
        if not self._can_manage_chat(ctx, ctx.chat_id) or hours not in (0, 1, 3, 6, 12, 24, 48):
            return await ctx.toast("Нет доступа")
        service.change_option(ctx.repository, ctx.chat_id, "joke", "interval", hours * 3600)
        await ctx.repository.save()
        await self.cb_card(ctx, "joke", origin)

    @on_callback("settings:custom", schema="<origin:str>")
    async def cb_custom(self, ctx, origin):
        if not self._can_manage_chat(ctx, ctx.chat_id):
            return await ctx.toast("Только администратор чата")
        await self.start_wizard("interval", ctx, origin=origin)

    @wizard("interval", ask("duration", "Сколько ждать? Например, 30m или 2h30m."))
    async def interval_done(self, ctx, duration: str, origin: str):
        from steward.helpers.duration import parse_duration
        if not self._can_manage_chat(ctx, ctx.chat_id):
            return await ctx.reply("Только администратор чата")
        try:
            delta = parse_duration(duration.strip())
            if not delta or not 0 < delta.total_seconds() <= 31536000:
                raise ValueError()
            service.change_option(ctx.repository, ctx.chat_id, "joke", "interval", int(delta.total_seconds()))
        except (ValueError, OverflowError):
            return await ctx.reply("Нужен интервал от секунды до года.")
        await ctx.repository.save()
        await self.cb_card(ctx, "joke", origin)

    _NOTIFY_FIELDS = {"fr": "fr_notifications_enabled", "bills": "bills_notifications_enabled"}

    @on_callback("settings:notify_tab", schema="")
    async def cb_notify_tab(self, ctx):
        from steward.helpers.webapp import get_bills_deep_link
        rows = []
        if ctx.chat_id < 0 and (url := get_webapp_deep_link(ctx.bot, "preferences")):
            rows.append([Button("Открыть личные настройки", url=url)])
        else:
            for key, label in (("fr", "Предложения для бота"), ("bills", "Платежи и счета")):
                if ctx.chat_id > 0:
                    label += " · " + ("Вкл" if self._notify_state(ctx, self._NOTIFY_FIELDS[key]) else "Выкл")
                rows.append([self.button(label, "notify_toggle", key=key)])
        if url := get_bills_deep_link(ctx.bot, "details"):
            rows.append([Button("Платёжные реквизиты", url=url)])
        rows.append([self._root_button(ctx)])
        await self._show(ctx, "Личные уведомления действуют во всех чатах.\n"
                        "Тихие часы — /bills notify\nРеквизиты — /bills details в личке.", rows)

    @on_callback("settings:notify_toggle", schema="<key:literal[fr|bills]>")
    async def cb_notify_toggle(self, ctx, key):
        user = next((u for u in ctx.repository.db.users if u.id == ctx.user_id), None)
        if not user:
            return await ctx.toast("Сначала напиши сообщение")
        field = self._NOTIFY_FIELDS[key]
        setattr(user, field, not getattr(user, field))
        await ctx.repository.save()
        if ctx.chat_id < 0:
            return await ctx.toast("Уведомления включены" if getattr(user, field) else "Уведомления выключены")
        await self.cb_notify_tab(ctx)

    # Legacy chart keyboards sent before cards were introduced.
    @on_callback("settings:chart_toggle", schema="<chat_id:int>")
    async def cb_chart_toggle(self, ctx: FeatureContext, chat_id: int):
        if not self._can_manage_chat(ctx, chat_id):
            await ctx.toast("Только администратор чата или бота")
            return
        settings = ctx.repository.chat_settings_for(chat_id)
        settings.curse_daily_chart_enabled = not settings.curse_daily_chart_enabled
        await self.chat_settings_col.save()
        await self._render_curse_options(ctx, chat_id)

    @on_callback("settings:curse_options", schema="<chat_id:int>")
    async def cb_curse_options(self, ctx: FeatureContext, chat_id: int):
        await self._render_curse_options(ctx, chat_id)

    async def _render_curse_options(self, ctx: FeatureContext, chat_id: int):
        if not self._can_view_chat(ctx, chat_id):
            await ctx.toast("Нет доступа к настройкам этого чата")
            return

        chat = ctx.repository.get_chat(chat_id)
        chat_name = chat.name if chat else str(chat_id)
        settings = ctx.repository.chat_settings_for(chat_id)
        enabled = settings.curse_daily_chart_enabled
        text = tg.join(
            "🤬 ", tg.bold("/curse"), " — ", chat_name, "\n\nЕжедневный график матов: ",
            "включён" if enabled else "выключен",
        )
        rows: list[list[Button]] = []
        if self._can_manage_chat(ctx, chat_id):
            rows.append([
                Button(
                    "✅ Ежедневный график" if enabled else "❌ Ежедневный график",
                    callback_data=self._cb("chart_toggle", chat_id=chat_id),
                )
            ])
        rows.append([
            Button(
                "⏎ Назад",
                callback_data=self._cb("cap_drill", chat_id=chat_id, cap="stats"),
            )
        ])
        await ctx.edit(text, keyboard=Keyboard(rows))

    @on_callback("settings:admins_tab", schema="<chat_id:int>")
    async def cb_admins_tab(self, ctx: FeatureContext, chat_id: int):
        if not self._can_manage_chat(ctx, chat_id):
            await ctx.toast("Только администратор чата или бота")
            return
        await self.paginate(ctx, "admins", metadata=str(chat_id))

    @on_callback("settings:roles_tab", schema="")
    async def cb_roles_tab(self, ctx: FeatureContext):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        await self.paginate(ctx, "roles", metadata="")

    @on_callback("settings:cap_all_on", schema="<chat_id:int>|<cap:str>")
    @on_callback("settings:cap_all_off", schema="<chat_id:int>|<cap:str>")
    @on_callback("settings:cap_toggle", schema="<chat_id:int>|<cap:str>")
    @on_callback("settings:cap_drill", schema="<chat_id:int>|<cap:str>")
    async def cb_cap_drill(self, ctx, chat_id, cap):
        await self.cb_caps_tab(ctx, ctx.chat_id)

    @on_callback("settings:feat_toggle", schema="<chat_id:int>|<cap:str>|<feat:str>")
    async def cb_feat_toggle(self, ctx, chat_id, cap, feat):
        entry = service.FEATURES.get(feat)
        if not entry or cap != entry.category or not self._can_manage_chat(ctx, chat_id):
            return await ctx.toast("Нет доступа")
        if entry.confirm or entry.section == "system":
            return await self.cb_card(ctx, feat, "direct")
        service.change_feature(ctx.repository, chat_id, feat, not service.enabled(ctx.repository, chat_id, feat))
        await ctx.repository.save()
        await self.cb_card(ctx, feat, "direct")

    @on_callback("settings:admin_toggle", schema="<chat_id:int>|<user_id:int>")
    async def cb_admin_toggle(self, ctx: FeatureContext, chat_id: int, user_id: int):
        if chat_id >= 0 or not self._can_manage_chat(ctx, chat_id):
            return await ctx.toast("Нет доступа")

        user = next(
            (user for user in ctx.repository.users_in_chat(chat_id) if user.id == user_id),
            None,
        )
        if user is None:
            await ctx.toast("Пользователь не состоит в этом чате")
            return

        settings = ctx.repository.chat_settings_for(chat_id)
        if user_id in settings.chat_admins:
            settings.chat_admins.discard(user_id)
        else:
            settings.chat_admins.add(user_id)
        await self.chat_settings_col.save()
        await self.paginate(ctx, "admins", metadata=str(chat_id))

    @paginated("admins", per_page=10, header="👥 Управление доступом", parse_mode="HTML")
    def admins_page(self, ctx: FeatureContext, metadata: str):
        chat_id = int(metadata) if metadata else 0
        can_manage = self._can_manage_chat(ctx, chat_id)
        if not can_manage:
            return [], (lambda batch: "Только администратор чата или бота"), None

        settings = ctx.repository.chat_settings_for(chat_id)
        members = ctx.repository.users_in_chat(chat_id)
        members.sort(key=lambda u: (u.id not in settings.chat_admins, (u.username or "").lower(), u.id))

        def display(u) -> str:
            if u.username:
                return f"@{u.username}"
            if u.first_name:
                return u.first_name
            return str(u.id)

        keyboard = Keyboard([[self._root_button(ctx)]])

        def render(batch):
            chat = ctx.repository.get_chat(chat_id)
            title = chat.name if chat else str(chat_id)
            lines = [tg.bold(title), "Администраторы Telegram управляют ботом автоматически.", ""]
            keyboard.rows.clear()
            for u in batch:
                is_admin = u.id in settings.chat_admins
                label = ("Снять " if is_admin else "Назначить ") + display(u)
                lines.append(f"• {display(u)}" + (" ★ управляющий" if is_admin else ""))
                keyboard.append_row(self.button(label, "admin_toggle", chat_id=chat_id, user_id=u.id))
            keyboard.append_row(self._root_button(ctx))
            return tg.join(*lines, sep="\n")

        return members, render, keyboard

    # ── Roles ──────────────────────────────────────────────────────────────

    @paginated("roles", per_page=50, header="🎭 Роли", parse_mode="HTML")
    def roles_page(self, ctx: FeatureContext, metadata: str):
        if not ctx.repository.is_admin(ctx.user_id):
            return [], (lambda batch: "Только администратор бота"), None

        roles: list[Role] = list(ctx.repository.db.roles)
        roles.sort(key=lambda r: r.id)

        def render(batch):
            if not batch:
                return "Ролей пока нет"
            lines = []
            for r in batch:
                count_users = sum(1 for ur in ctx.repository.db.user_roles if ur.role_id == r.id)
                lines.append(
                    tg.join("• ", tg.bold(r.name), f" — {count_users} чел · {len(r.permissions)} прав")
                )
            return tg.join(*lines, sep="\n")

        rows: list[list[Button]] = []
        for r in roles:
            rows.append([
                Button(f"🎭 {r.name}", callback_data=self._cb("role_open", role_id=r.id)),
                Button("✏", callback_data=self._cb("role_rename", role_id=r.id)),
                Button("🗑", callback_data=self._cb("role_delete", role_id=r.id)),
            ])
        rows.append([Button("➕ Создать роль", callback_data=self._cb("role_create"))])
        rows.append([Button("⏎ Назад", callback_data=self._cb("section", name="system"))])
        extra = Keyboard(rows)
        return roles, render, extra

    @on_callback("settings:role_open", schema="<role_id:int>")
    async def cb_role_open(self, ctx: FeatureContext, role_id: int):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        await self.paginate(ctx, "role_view", metadata=str(role_id))

    @paginated("role_view", per_page=100, header="", parse_mode="HTML")
    def role_view_page(self, ctx: FeatureContext, metadata: str):
        if not ctx.repository.is_admin(ctx.user_id):
            return [], (lambda batch: "Только администратор бота"), None

        role_id = int(metadata) if metadata else 0
        role = next((r for r in ctx.repository.db.roles if r.id == role_id), None)
        if role is None:
            return [], (lambda batch: "Роль не найдена"), None
        known = self.known_permissions()
        # ensure permissions on role that aren't in known are still shown
        for p in role.permissions:
            if p not in known:
                known.append(p)

        users_in_role = [
            u for u in ctx.repository.db.users
            if any(
                ur.user_id == u.id and ur.role_id == role.id
                for ur in ctx.repository.db.user_roles
            )
        ]

        def render(batch):
            users_text = "\n".join(
                f"  • @{u.username}" if u.username else f"  • id={u.id}"
                for u in users_in_role
            ) or "  (никого)"
            return tg.join("🎭 ", tg.bold(role.name), "\n\nПользователи:\n", users_text)

        rows: list[list[Button]] = []
        for perm in known:
            icon = "✅" if perm in role.permissions else "❌"
            rows.append([Button(
                f"{icon} {perm}",
                callback_data=self._cb("role_perm_toggle", role_id=role.id, perm=perm),
            )])
        rows.append([
            Button("➕ Добавить пользователя", callback_data=self._cb("role_user_add", role_id=role.id)),
        ])
        for u in users_in_role[:20]:
            label = f"✖ @{u.username}" if u.username else f"✖ id={u.id}"
            rows.append([Button(
                label,
                callback_data=self._cb("role_user_remove", role_id=role.id, user_id=u.id),
            )])
        rows.append([Button("⏎ Назад", callback_data=self._cb("roles_tab"))])
        return known, render, Keyboard(rows)

    @on_callback("settings:role_perm_toggle", schema="<role_id:int>|<perm:str>")
    async def cb_role_perm_toggle(self, ctx: FeatureContext, role_id: int, perm: str):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        role = next((r for r in ctx.repository.db.roles if r.id == role_id), None)
        if role is None:
            await ctx.toast("Роль не найдена")
            return
        if perm in role.permissions:
            role.permissions.discard(perm)
        else:
            role.permissions.add(perm)
        await self.roles_col.save()
        await self.paginate(ctx, "role_view", metadata=str(role_id))

    @on_callback("settings:role_user_remove", schema="<role_id:int>|<user_id:int>")
    async def cb_role_user_remove(self, ctx: FeatureContext, role_id: int, user_id: int):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        ctx.repository.db.user_roles = [
            ur for ur in ctx.repository.db.user_roles
            if not (ur.role_id == role_id and ur.user_id == user_id)
        ]
        await ctx.repository.save()
        await self.paginate(ctx, "role_view", metadata=str(role_id))

    @on_callback("settings:role_delete", schema="<role_id:int>")
    async def cb_role_delete(self, ctx: FeatureContext, role_id: int):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        ctx.repository.db.roles = [r for r in ctx.repository.db.roles if r.id != role_id]
        ctx.repository.db.user_roles = [
            ur for ur in ctx.repository.db.user_roles if ur.role_id != role_id
        ]
        await ctx.repository.save()
        await self.paginate(ctx, "roles", metadata="")

    # ── Role create / rename / add-user wizards ─────────────────────────────

    @on_callback("settings:role_create", schema="")
    async def cb_role_create(self, ctx: FeatureContext):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        await self.start_wizard("role_create", ctx)

    @wizard(
        "role_create",
        ask("name", "Название роли:"),
    )
    async def role_create_done(self, ctx: FeatureContext, name: str):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply("Только администратор бота")
            return
        name = (name or "").strip()
        if not name:
            await ctx.reply("Пустое название")
            return
        next_id = (max((r.id for r in ctx.repository.db.roles), default=0) + 1)
        role = Role(id=next_id, name=name, permissions=set())
        ctx.repository.db.roles.append(role)
        await ctx.repository.save()
        await ctx.reply(tg.join("Роль ", tg.bold(name), " создана. /settings → 🎭 Роли"))

    @on_callback("settings:role_rename", schema="<role_id:int>")
    async def cb_role_rename(self, ctx: FeatureContext, role_id: int):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        await self.start_wizard("role_rename", ctx, role_id=role_id)

    @wizard(
        "role_rename",
        ask("new_name", "Новое название:"),
    )
    async def role_rename_done(self, ctx: FeatureContext, role_id: int, new_name: str):
        role = next((r for r in ctx.repository.db.roles if r.id == role_id), None)
        if role is None:
            await ctx.reply("Роль не найдена")
            return
        role.name = (new_name or "").strip() or role.name
        await ctx.repository.save()
        await ctx.reply(tg.join("Переименовано в ", tg.bold(role.name)))

    @on_callback("settings:role_user_add", schema="<role_id:int>")
    async def cb_role_user_add(self, ctx: FeatureContext, role_id: int):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.toast("Только администратор бота")
            return
        await self.start_wizard("role_user_add", ctx, role_id=role_id)

    @wizard(
        "role_user_add",
        ask("target", "Пользователь (@username или id):"),
    )
    async def role_user_add_done(self, ctx: FeatureContext, role_id: int, target: str):
        if not ctx.repository.is_admin(ctx.user_id):
            await ctx.reply("Только администратор бота")
            return
        uid = self._resolve_user(target)
        if uid is None:
            await ctx.reply("Пользователь не найден. Попроси его написать что-нибудь сначала.")
            return
        if any(ur.user_id == uid and ur.role_id == role_id for ur in ctx.repository.db.user_roles):
            await ctx.reply("Уже в этой роли")
            return
        ctx.repository.db.user_roles.append(UserRole(user_id=uid, role_id=role_id))
        await ctx.repository.save()
        await ctx.reply("Добавлен")

    # ── Helpers ────────────────────────────────────────────────────────────

    def _cb(self, action: str, **values) -> str:
        return self.cb(f"settings:{action}")(**values)

    def _notify_state(self, ctx: FeatureContext, field: str) -> bool:
        user = next((u for u in ctx.repository.db.users if u.id == ctx.user_id), None)
        return getattr(user, field, True) if user else True

    def _can_manage_chat(self, ctx: FeatureContext, chat_id: int) -> bool:
        if ctx.chat_id != chat_id:
            return False
        return ctx.repository.is_chat_admin(ctx.user_id, chat_id)

    def _can_view_chat(self, ctx: FeatureContext, chat_id: int) -> bool:
        return ctx.chat_id == chat_id and (
            self._can_manage_chat(ctx, chat_id) or ctx.repository.user_is_in_chat(ctx.user_id, chat_id)
        )

    def _feature_button_label(self, cls: type) -> str:
        settings_label = getattr(cls, "settings_label", None)
        if settings_label:
            return settings_label
        command = getattr(cls, "command", None)
        if command:
            return f"/{command}"
        # passive feature — use class name humanized
        name = cls.__name__.removesuffix("Feature")
        return f"{name} (пассивно)"

    def _resolve_user(self, target: str) -> int | None:
        target = (target or "").strip()
        if not target:
            return None
        if target.startswith("@"):
            username = target[1:].lower()
            for u in self.repository.db.users:
                if not u.is_bot and u.username and u.username.lower() == username:
                    return u.id
            return None
        try:
            user_id = int(target)
        except ValueError:
            return None
        user = next(
            (user for user in self.repository.db.users if user.id == user_id),
            None,
        )
        return user_id if user and not user.is_bot else None

    # Static no-op callback so disabled toggles do not raise
    @on_callback("settings:noop", schema="")
    async def cb_noop(self, ctx: FeatureContext):
        await ctx.toast("Нет прав")
