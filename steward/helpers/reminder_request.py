import re
from datetime import datetime

from telegram import Message

from steward.delayed_action.reminder import CompletedReminder, ReminderDelayedAction, ReminderGenerator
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


def preview_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def format_reminder(r: ReminderDelayedAction) -> str:
    return f"№{r.id} · {_schedule(r.generator)} — {preview_text(r.text, 240)}"


def format_completed(r: CompletedReminder) -> str:
    time_str = r.completed_at.astimezone(MINSK).strftime("%d.%m.%Y в %H:%M")
    count_str = f" (×{r.fired_count})" if r.fired_count > 1 else ""
    return f"№{r.id} · {time_str}{count_str} — {preview_text(r.text, 240)}"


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
    return f"{_schedule(generator)} (Минск)\n{preview_text(text, 1000)}"


def next_reminder_id(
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
