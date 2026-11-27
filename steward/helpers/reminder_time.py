import re
from calendar import isleap
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MINSK = ZoneInfo("Europe/Minsk")
_TIME_HINT = "Не могу распознать время. Попробуй «через 15 минут», «завтра в 9» или «20.06.2027 12:00»."
_INVALID_DATE = "Проверь дату и время. Например, 20.06.2027 12:00."
_PART_END = r"(?=\s|$)"
_SHORT_INTERVAL = re.compile(r"(?=\d)(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?" + _PART_END)
_UNITS = {
    **dict.fromkeys(("секунду", "секунды", "секунд"), 1),
    **dict.fromkeys(("минуту", "минуты", "минут"), 60),
    "полчаса": 1800,
    **dict.fromkeys(("час", "часа", "часов"), 3600),
    **dict.fromkeys(("день", "дня", "дней"), 86400),
    **dict.fromkeys(("неделю", "недели", "недель"), 604800),
}
_DURATION = re.compile(r"(?:(\d+)\s+)?(" + "|".join(_UNITS) + ")" + _PART_END, re.I)
_CLOCK = re.compile(
    r"(?:в\s+(\d{1,2})(?::(\d{2}))?|(\d{1,2}):(\d{2}))"
    r"(?:\s+(утра|дня|вечера|ночи))?" + _PART_END, re.I,
)
_RELATIVE_DAYS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
_WEEKDAYS = ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье")
_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
           "сентября", "октября", "ноября", "декабря")
_DAY = re.compile(
    rf"(?:(?P<relative>{'|'.join(_RELATIVE_DAYS)})"
    rf"|(?:во?\s+)?(?P<weekday>{'|'.join(_WEEKDAYS)})"
    r"|(?P<numeric>\d+\.\d[\d.]*)"
    rf"|(?P<day>\d{{1,2}})\s+(?P<month>{'|'.join(_MONTHS)})(?:\s+(?P<year>\d{{4}}))?)"
    + _PART_END, re.I,
)


def _duration(value: str) -> tuple[timedelta, str] | None:
    if match := _SHORT_INTERVAL.match(value):
        d, h, m, s = (int(n or 0) for n in match.groups())
        return timedelta(days=d, hours=h, minutes=m, seconds=s), value[match.end():].lstrip()
    if not re.match(r"через\s+\S", value, re.I):
        return None
    rest = value.split(maxsplit=1)[1]
    total = 0
    match = _DURATION.match(rest)
    while match:
        number, unit = match.groups()
        total += int(number or 1) * _UNITS[unit.lower()]
        rest = rest[match.end():].lstrip()
        tail = re.sub(r"^и\s+", "", rest, flags=re.I)
        match = _DURATION.match(tail) if tail != rest or tail[:1].isdigit() else None
        if match:
            rest = tail
    if not total:
        raise ValueError(_TIME_HINT)
    return timedelta(seconds=total), rest


def _on_day(day: re.Match, at: datetime, now: datetime) -> datetime:
    if relative := day["relative"]:
        return at + timedelta(days=_RELATIVE_DAYS[relative.lower()])
    if weekday := day["weekday"]:
        offset = (_WEEKDAYS.index(weekday.lower()) - now.weekday()) % 7
        if offset == 0 and at <= now:
            offset = 7
        return at + timedelta(days=offset)
    if numeric := day["numeric"]:
        match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2}|\d{4}))?", numeric)
        if not match:
            raise ValueError(_INVALID_DATE)
        d, m, y = match.groups()
        month = int(m)
    else:
        d, y = day["day"], day["year"]
        month = _MONTHS.index(day["month"].lower()) + 1
    if y:
        year = int(y) + (2000 if len(y) == 2 else 0)
    else:
        year = now.year
        if (month, int(d), at.time()) <= (now.month, now.day, now.time()):
            year += 1
        if month == 2 and int(d) == 29:
            while not isleap(year):
                year += 1
    try:
        return at.replace(year=year, month=month, day=int(d))
    except ValueError:
        raise ValueError(_INVALID_DATE) from None


class MissingReminderClock(ValueError):
    pass


def parse_reminder_time(value: str, now: datetime) -> tuple[datetime, int | None, str]:
    value = value.strip()
    now = now.astimezone(MINSK)
    try:
        duration = _duration(value)
        if duration:
            delta, rest = duration
            if delta <= timedelta(0):
                raise ValueError("Укажи интервал больше нуля.")
            return (now + delta).astimezone(timezone.utc), int(delta.total_seconds()), rest

        day = _DAY.match(value)
        rest = value[day.end():].lstrip() if day else value
        clock = _CLOCK.match(rest)
        if not clock:
            if day:
                raise MissingReminderClock("Укажи время, например «завтра в 9:00».")
            raise ValueError(_TIME_HINT)
        rest = rest[clock.end():].lstrip()
        if not day and (day := _DAY.match(rest)):
            rest = rest[day.end():].lstrip()
        hour = int(clock[1] or clock[3])
        minute = int(clock[2] or clock[4] or 0)
        if period := clock[5]:
            if not 1 <= hour <= 12:
                raise ValueError(_INVALID_DATE)
            hour = hour % 12 + (12 if period.lower() in ("дня", "вечера") else 0)
        if hour > 23 or minute > 59:
            raise ValueError(_INVALID_DATE)
        at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day:
            at = _on_day(day, at, now)
            if at <= now:
                raise ValueError("Это время уже прошло. Укажи будущую дату и время.")
        elif at <= now:
            at += timedelta(days=1)
        return at.astimezone(timezone.utc), None if day else 86400, rest
    except OverflowError:
        raise ValueError("Слишком большой интервал. Укажи более близкое время.") from None
