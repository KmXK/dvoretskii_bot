import re
from datetime import datetime, timezone

from telegram import Message

from steward.delayed_action.reminder import (
    CompletedReminder,
    ReminderDelayedAction,
    ReminderGenerator,
)
from steward.framework import (
    Feature,
    FeatureContext,
    Keyboard,
    collection,
    paginated,
    subcommand,
)
from steward.helpers.reminder_time import MINSK, parse_reminder_time

_REPEAT_RE = re.compile(r"x(\d+|\*)")


_DAY_NAMES: dict[str, int | list[int]] = {
    "пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5, "вс": 6,
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
    "weekday": [0, 1, 2, 3, 4], "weekend": [5, 6],
}
_DAY_NAMES_SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def _parse_days(s: str) -> list[int] | None:
    s = s.lower()
    if s in _DAY_NAMES:
        val = _DAY_NAMES[s]
        return val if isinstance(val, list) else [val]
    days = set()
    for part in s.split(","):
        part = part.strip()
        if "-" in part:
            start, end = part.split("-", 1)
            si = _DAY_NAMES.get(start.strip())
            ei = _DAY_NAMES.get(end.strip())
            if si is None or ei is None or isinstance(si, list) or isinstance(ei, list):
                return None
            if si <= ei:
                days.update(range(si, ei + 1))
            else:
                days.update(range(si, 7))
                days.update(range(0, ei + 1))
        else:
            idx = _DAY_NAMES.get(part)
            if idx is None or isinstance(idx, list):
                return None
            days.add(idx)
    return sorted(days) if days else None


def _format_days(days: list[int]) -> str:
    if not days:
        return ""
    if days == [0, 1, 2, 3, 4]:
        return "пн-пт"
    if days == [5, 6]:
        return "сб-вс"
    if days == [0, 1, 2, 3, 4, 5, 6]:
        return ""
    ranges = []
    start = days[0]
    end = days[0]
    for d in days[1:]:
        if d == end + 1:
            end = d
        else:
            ranges.append((start, end))
            start = end = d
    ranges.append((start, end))
    parts = []
    for s, e in ranges:
        if s == e:
            parts.append(_DAY_NAMES_SHORT[s])
        elif e - s == 1:
            parts.append(f"{_DAY_NAMES_SHORT[s]},{_DAY_NAMES_SHORT[e]}")
        else:
            parts.append(f"{_DAY_NAMES_SHORT[s]}-{_DAY_NAMES_SHORT[e]}")
    return ",".join(parts)


def _format_interval(seconds: int) -> str:
    for size, label in ((86400, "дн."), (3600, "ч"), (60, "мин")):
        if seconds % size == 0:
            return f"{seconds // size} {label}"
    return f"{seconds} с"


def _schedule(gen: ReminderGenerator) -> str:
    when = gen.next_fire.astimezone(MINSK).strftime("%d.%m.%Y в %H:%M")
    if not gen.interval_seconds:
        return when
    days = _format_days(gen.days) if gen.days else ""
    interval = _format_interval(gen.interval_seconds)
    pattern = (days or "ежедневно") if gen.interval_seconds == 86400 else f"интервал {interval}"
    if days and gen.interval_seconds != 86400:
        pattern += f", {days}"
    count = f", осталось {gen.repeat_remaining}" if gen.repeat_remaining is not None else ""
    return f"{when} · {pattern}{count}"


def _preview(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _format_reminder(r: ReminderDelayedAction) -> str:
    return f"№{r.id} · {_schedule(r.generator)} — {_preview(r.text, 240)}"


def _format_completed(r: CompletedReminder) -> str:
    time_str = r.completed_at.astimezone(MINSK).strftime("%d.%m.%Y в %H:%M")
    count_str = f" (×{r.fired_count})" if r.fired_count > 1 else ""
    return f"№{r.id} · {time_str}{count_str} — {_preview(r.text, 240)}"


def parse_reminder_request(args: str, now: datetime, source: Message | None = None) -> tuple[ReminderGenerator, str]:
    next_fire, interval, text = parse_reminder_time(args, now)
    repeat_count = None
    days = None
    has_repeat = False
    while text:
        token, *tail = text.split(maxsplit=1)
        if match := _REPEAT_RE.fullmatch(token):
            repeat_count = None if match[1] == "*" else int(match[1])
            if repeat_count == 0:
                raise ValueError("Укажи число повторов больше нуля.")
        elif parsed_days := _parse_days(token):
            days = parsed_days
        else:
            break
        has_repeat = True
        text = tail[0] if tail else ""

    if has_repeat and not interval:
        raise ValueError("Для повтора укажи интервал или время суток, например /remind 9:00 x3 зарядка.")
    if not text and source:
        text = source.text or source.caption or "Вернуться к сообщению"
    if not text:
        raise ValueError("Укажи текст напоминания или ответь этой командой на сообщение.")

    generator = ReminderGenerator(
        next_fire=next_fire, interval_seconds=interval if has_repeat else None,
        repeat_remaining=repeat_count, days=days,
    )
    generator.skip_to_allowed_day()
    return generator, text


def describe_reminder(generator: ReminderGenerator, text: str) -> str:
    return f"{_schedule(generator)} (Минск)\n{_preview(text, 1000)}"


def _next_reminder_id(
    delayed_actions,
    completed_reminders,
) -> int:
    max_id = 0
    for a in delayed_actions:
        if isinstance(a, ReminderDelayedAction) and isinstance(a.id, int):
            max_id = max(max_id, a.id)
    for r in completed_reminders:
        if isinstance(r.id, int):
            max_id = max(max_id, r.id)
    return max_id + 1


class RemindFeature(Feature):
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
    async def usage(self, ctx: FeatureContext):
        await ctx.reply(
            "Когда и о чём напомнить? Время по Минску.\n\n"
            "/remind через полчаса проверить духовку\n"
            "/remind завтра в 9 взять паспорт\n"
            "/remind 12:00 20.06.2027 встретиться у школы\n"
            "/remind 9:00 x* пн-пт открыть почту\n\n"
            "Ответь на сообщение командой /remind через час, чтобы вернуться к нему. "
            "Или напиши своими словами «Дворецкий, напомни мне…».\n\n"
            "/reminders — список с номерами\n"
            "/remind move <номер> завтра в 9 — перенести\n"
            "/remind edit <номер> новый текст\n"
            "/remind remove <номер>",
            markdown=False,
        )

    @subcommand("list", description="Список")
    async def list_(self, ctx: FeatureContext):
        await self._show_list(ctx)

    @subcommand("remove <id:int>", description="Удалить")
    async def remove(self, ctx: FeatureContext, id: int):
        chat_id = ctx.chat_id
        reminder = self.delayed_actions.find_one(
            lambda a: isinstance(a, ReminderDelayedAction) and a.id == id and a.chat_id == chat_id
        )
        if not reminder:
            await ctx.reply("Напоминание не найдено")
            return
        self.delayed_actions.remove(reminder)
        await self.delayed_actions.save()
        await ctx.reply(f"🗑 Удалено · {_preview(reminder.text, 500)}", markdown=False)

    @subcommand("move <id:int> <when:rest>", description="Перенести напоминание")
    async def move(self, ctx: FeatureContext, id: int, when: str):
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
        await ctx.reply(f"✅ Перенёс №{id} на {describe_reminder(reminder.generator, reminder.text)}", markdown=False)

    @subcommand("edit <id:int> <new_text:rest>", description="Изменить текст")
    async def edit(self, ctx: FeatureContext, id: int, new_text: str):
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
        await ctx.reply(f"✏️ Изменено\n{_preview(old_text, 500)} → {_preview(new_text, 500)}", markdown=False)

    @subcommand("<args:rest>", description="Создать напоминание", catchall=True)
    async def add(self, ctx: FeatureContext, args: str):
        if args.split(maxsplit=1)[0] in ("remove", "move", "edit", "list"):
            return False
        now = datetime.now(timezone.utc)
        source = ctx.message.reply_to_message
        try:
            generator, text = parse_reminder_request(args, now, source)
        except ValueError as exc:
            await ctx.reply(f"{exc}\nМожно также написать «Дворецкий, напомни…».", markdown=False)
            return

        reminder = ReminderDelayedAction(
            id=_next_reminder_id(self.delayed_actions, self.completed_reminders),
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            text=text,
            created_at=now,
            source_message_id=(source or ctx.message).message_id,
            generator=generator,
        )
        self.delayed_actions.add(reminder)
        await self.delayed_actions.save()
        await ctx.reply(
            f"✅ Напомню {describe_reminder(generator, text)}\n\nНапоминание №{reminder.id}",
            markdown=False,
        )

    @paginated("reminders", per_page=10, parse_mode=None)
    def reminders_page(self, ctx: FeatureContext, metadata: str):
        chat_id = ctx.chat_id
        if metadata == "completed":
            items = [r for r in self.completed_reminders if r.chat_id == chat_id]
            items.sort(key=lambda r: r.completed_at, reverse=True)
            items = items[:50]
            header = "✅ Завершённые напоминания · Минск"
            switch = "📋 Активные"
            switch_meta = "active"
            render = lambda batch: header + "\n\n" + "\n".join(_format_completed(r) for r in batch)
        else:
            items = [
                a for a in self.delayed_actions
                if isinstance(a, ReminderDelayedAction) and a.chat_id == chat_id
            ]
            items.sort(key=lambda r: r.generator.next_fire)
            header = "📋 Активные напоминания · Минск"
            switch = "✅ Завершённые"
            switch_meta = "completed"
            render = lambda batch: header + "\n\n" + "\n".join(_format_reminder(r) for r in batch)
        extra = Keyboard.row(
            self.page_button("reminders", switch, metadata=switch_meta, page=0)
        )
        return items, render, extra

    async def _show_list(self, ctx: FeatureContext):
        chat_id = ctx.chat_id
        active = [
            a for a in self.delayed_actions
            if isinstance(a, ReminderDelayedAction) and a.chat_id == chat_id
        ]
        completed = [r for r in self.completed_reminders if r.chat_id == chat_id]
        if not active and not completed:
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
    async def list_(self, ctx: FeatureContext):
        if self._proxy is None:
            self._proxy = RemindFeature()
            self._proxy.repository = self.repository
            self._proxy.bot = self.bot
        await self._proxy._show_list(ctx)
