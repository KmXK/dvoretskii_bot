from copy import deepcopy
from datetime import datetime, timezone
from typing import Literal

from steward.delayed_action.reminder import ReminderDelayedAction, ReminderGenerator
from steward.helpers.memory import future
from steward.features.reminder_dialogue import ReminderDialogue
from steward.framework import (
    CommandInput,
    Feature,
    FeatureContext,
    Keyboard,
    collection,
    paginated,
    subcommand,
    tool,
)
from steward.helpers.reminder_request import format_completed, format_reminder, preview_text, parse_reminder_request
from steward.helpers.reminder_time import MINSK, MissingReminderClock, parse_reminder_time


class RemindFeature(ReminderDialogue):
    command = "remind"
    description = "Создание напоминаний"
    help_examples = [
        "«напомни через 10 минут позвонить» → /remind 10m позвонить",
        "«каждый понедельник в 9 утра намаз» → /remind 9:00 x* пн намаз",
        "«каждый день в 22:00 выпить воду» → /remind 22:00 x* выпить воду",
    ]

    delayed_actions = collection("delayed_actions")
    completed_reminders = collection("completed_reminders")

    @subcommand("", description="Подсказка по использованию")
    async def usage(self, ctx: FeatureContext, _content: CommandInput):
        await ctx.reply(
            "Когда и о чём напомнить? Время по Минску.\n\n"
            "/remind через полчаса проверить духовку\n"
            "/remind завтра в 9 взять паспорт\n"
            "/remind 12:00 20.06.2027 встретиться у школы\n"
            "/remind 9:00 x* пн-пт открыть почту\n\n"
            "Ответь на сообщение командой /remind через час, чтобы вернуться к нему. "
            "Для афиши ответь «напомни за два дня». Чтобы поправить дату, ответь на подтверждение.\n"
            "Перешли сообщения и напиши «Дворецкий, что мы решили?» для списка договорённостей.\n\n"
            "/reminders — список с номерами\n"
            "/remind move <номер> завтра в 9 — перенести\n"
            "/remind edit <номер> новый текст\n"
            "/remind remove <номер>",
            markdown=False,
        )

    @subcommand("list", description="Список")
    async def list_(self, ctx: FeatureContext, _content: CommandInput):
        await self._show_list(ctx)

    @subcommand("remove <id:int>", description="Удалить")
    async def remove(self, ctx: FeatureContext, _content: CommandInput, id: int):
        chat_id = ctx.chat_id
        reminder = self.delayed_actions.find_one(
            lambda a: isinstance(a, ReminderDelayedAction) and a.id == id and a.chat_id == chat_id
        )
        if not reminder:
            await ctx.reply("Напоминание не найдено")
            return
        self.delayed_actions.remove(reminder)
        await self.delayed_actions.save()
        await ctx.reply(f"🗑 Удалено · {preview_text(reminder.text, 500)}", markdown=False)

    @subcommand("move <id:int> <when:rest>", description="Перенести напоминание")
    async def move(self, ctx: FeatureContext, _content: CommandInput, id: int, when: str):
        reminder = self.delayed_actions.find_one(
            lambda a: isinstance(a, ReminderDelayedAction) and a.id == id and a.chat_id == ctx.chat_id
        )
        if not reminder:
            await ctx.reply("Напоминание не найдено")
            return
        try:
            next_fire, _, rest = parse_reminder_time(when, datetime.now(timezone.utc))
            if rest:
                raise ValueError("После номера укажи только новое время.")
        except ValueError as exc:
            await ctx.reply(str(exc), markdown=False)
            return
        reminder.generator.next_fire = next_fire
        reminder.generator.skip_to_allowed_day()
        await self.delayed_actions.save()
        await self._receipt(ctx, reminder)

    @subcommand("edit <id:int> <new_text:rest>", description="Изменить текст")
    async def edit(self, ctx: FeatureContext, _content: CommandInput, id: int, new_text: str):
        chat_id = ctx.chat_id
        reminder = self.delayed_actions.find_one(
            lambda a: isinstance(a, ReminderDelayedAction) and a.id == id and a.chat_id == chat_id
        )
        if not reminder:
            await ctx.reply("Напоминание не найдено")
            return
        old_text = reminder.text
        reminder.text = new_text
        await self.delayed_actions.save()
        await ctx.reply(f"✏️ Изменено\n{preview_text(old_text, 500)} → {preview_text(new_text, 500)}", markdown=False)

    @subcommand("<args:rest>", description="Создать напоминание", catchall=True)
    async def add(self, ctx: FeatureContext, content: CommandInput, args: str):
        if args.split(maxsplit=1)[0] in ("remove", "move", "edit", "list"):
            return False
        now = datetime.now(timezone.utc)
        source = content.reply
        source_text = source.full_text if source else None
        if content.current.attachments:
            source = content.current
            source_text = ""  # Avoid using the command caption itself as the reminder.
        try:
            generator, text = parse_reminder_request(args, now, source_text)
        except ValueError as exc:
            if content.first_image() or isinstance(exc, MissingReminderClock):
                if await self.start_reminder(ctx, args, source=content.reply.message if content.reply else None):
                    return
            await ctx.reply(f"{exc}\nМожно также написать «Дворецкий, напомни…».", markdown=False)
            return

        await self.store_reminder(ctx, generator, text, (source or content.current).message_id)

    def _active_reminders(self, chat_id: int):
        return sorted(
            (a for a in self.delayed_actions if isinstance(a, ReminderDelayedAction) and a.chat_id == chat_id),
            key=lambda r: r.generator.next_fire,
        )

    def _mine(self, ctx, id):
        for item in self._active_reminders(ctx.chat_id):
            if item.id == id and item.user_id == ctx.user_id:
                return item
        raise ValueError("Активное напоминание с таким номером у тебя не найдено.")

    def _create_preview(self, ctx, when, text):
        if not text.strip():
            raise ValueError("Укажи текст напоминания.")
        return f"Напомнить {future(when):%d.%m.%Y в %H:%M} по Минску?\n{text.strip()}"

    @tool(confirm=_create_preview)
    async def reminder_create(self, ctx, when: str, text: str):
        """Создать напоминание в этой беседе. when — точная дата YYYY-MM-DD HH:MM по Минску."""
        at = future(when).astimezone(timezone.utc)
        reminder = await self.store_reminder(ctx, ReminderGenerator(at), text.strip(),
                                             ctx.request_cache.get("agent_source"), receipt=False)
        return f"Напоминание №{reminder.id} · {when} по Минску\n{reminder.text}"

    def _change(self, ctx, id, when, text):
        old = self._mine(ctx, id)
        new = deepcopy(old)
        if when:
            new.generator.next_fire = future(when).astimezone(timezone.utc)
            new.generator.skip_to_allowed_day()
        if text.strip():
            new.text = text.strip()
        if new == old:
            raise ValueError("Укажи новый текст или время.")
        return old, new

    @staticmethod
    def _full_label(item):
        return f"№{item.id} · {item.generator.next_fire.astimezone(MINSK):%d.%m.%Y %H:%M} Минск · {item.text}"

    def _update_preview(self, ctx, **args):
        old, new = self._change(ctx, **args)
        return f"Изменить напоминание №{old.id}?\n{self._full_label(old)}\n→ {self._full_label(new)}"

    @tool(confirm=_update_preview)
    async def reminder_update(self, ctx, id: int, when: str = "", text: str = ""):
        """Изменить своё напоминание. when — YYYY-MM-DD HH:MM по Минску. Пустое поле оставь без изменений."""
        old, new = self._change(ctx, id, when, text)
        old.generator, old.text = new.generator, new.text
        await ctx.repository.save()
        return f"Изменено · {format_reminder(old)}"

    def _remove_preview(self, ctx, id):
        return f"Удалить напоминание?\n{self._full_label(self._mine(ctx, id))}"

    @tool(confirm=_remove_preview)
    async def reminder_delete(self, ctx, id: int):
        """Удалить своё активное напоминание по номеру."""
        self.delayed_actions.remove(self._mine(ctx, id))
        await self.delayed_actions.save()
        return f"Напоминание №{id} удалено."

    @tool(status="Смотрю напоминания…")
    async def chat_reminders(self, ctx: FeatureContext, status: Literal["active", "completed"] = "active",
                             mine: bool = False, query: str = ""):
        """Напоминания этой беседы. mine — только свои. query — фрагмент текста. Даты в ISO 8601."""
        items = self._active_reminders(ctx.chat_id) if status == "active" else self._completed(ctx.chat_id)
        return [
            {"id": r.id, "text": r.text, "mine": r.user_id == ctx.user_id,
             **({"next_fire": r.generator.next_fire.isoformat()} if status == "active"
                else {"completed": r.completed_at.isoformat(), "times": r.fired_count})}
            for r in items if (not mine or r.user_id == ctx.user_id) and query.casefold() in r.text.casefold()
        ]

    def _completed(self, chat_id):
        return sorted(self.completed_reminders.filter(chat_id=chat_id), key=lambda r: r.completed_at, reverse=True)

    @paginated("reminders", per_page=10, parse_mode=None)
    def reminders_page(self, ctx: FeatureContext, metadata: str):
        chat_id = ctx.chat_id
        if metadata == "completed":
            items = self._completed(chat_id)
            items = items[:50]
            header = "✅ Завершённые напоминания · Минск"
            switch = "📋 Активные"
            switch_meta = "active"
            render = lambda batch: header + "\n\n" + "\n".join(format_completed(r) for r in batch)
        else:
            items = self._active_reminders(chat_id)
            header = "📋 Активные напоминания · Минск"
            switch = "✅ Завершённые"
            switch_meta = "completed"
            render = lambda batch: header + "\n\n" + "\n".join(format_reminder(r) for r in batch)
        extra = Keyboard.row(
            self.page_button("reminders", switch, metadata=switch_meta, page=0)
        )
        return items, render, extra

    async def _show_list(self, ctx: FeatureContext):
        chat_id = ctx.chat_id
        if not self._active_reminders(chat_id) and not any(r.chat_id == chat_id for r in self.completed_reminders):
            await ctx.reply("Напоминаний нет")
            return
        await self.paginate(ctx, "reminders", metadata="active")


class RemindersFeature(Feature):
    command = "reminders"
    description = "Список напоминаний"

    delayed_actions = collection("delayed_actions")
    completed_reminders = collection("completed_reminders")

    def __init__(self):
        super().__init__()
        self._proxy: RemindFeature | None = None

    @subcommand("", description="Список")
    async def list_(self, ctx: FeatureContext, _content: CommandInput):
        if self._proxy is None:
            self._proxy = RemindFeature()
            self._proxy.repository = self.repository
            self._proxy.bot = self.bot
        await self._proxy._show_list(ctx)
