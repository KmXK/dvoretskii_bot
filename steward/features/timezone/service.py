import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

OFFSET_RE = re.compile(r"[+-]?\d{1,2}(?::(?:00|30|45))?")

CITY_TIMEZONES: dict[str, str] = {
    "москва": "Europe/Moscow",
    "санкт-петербург": "Europe/Moscow",
    "петербург": "Europe/Moscow",
    "питер": "Europe/Moscow",
    "новосибирск": "Asia/Novosibirsk",
    "екатеринбург": "Asia/Yekaterinburg",
    "казань": "Europe/Moscow",
    "красноярск": "Asia/Krasnoyarsk",
    "самара": "Europe/Samara",
    "омск": "Asia/Omsk",
    "уфа": "Asia/Yekaterinburg",
    "пермь": "Asia/Yekaterinburg",
    "волгоград": "Europe/Volgograd",
    "владивосток": "Asia/Vladivostok",
    "хабаровск": "Asia/Vladivostok",
    "иркутск": "Asia/Irkutsk",
    "калининград": "Europe/Kaliningrad",
    "киев": "Europe/Kyiv",
    "минск": "Europe/Minsk",
    "алматы": "Asia/Almaty",
    "ташкент": "Asia/Tashkent",
    "тбилиси": "Asia/Tbilisi",
    "баку": "Asia/Baku",
    "ереван": "Asia/Yerevan",
    "london": "Europe/London",
    "лондон": "Europe/London",
    "new york": "America/New_York",
    "нью-йорк": "America/New_York",
    "los angeles": "America/Los_Angeles",
    "лос-анджелес": "America/Los_Angeles",
    "tokyo": "Asia/Tokyo",
    "токио": "Asia/Tokyo",
    "beijing": "Asia/Shanghai",
    "пекин": "Asia/Shanghai",
    "dubai": "Asia/Dubai",
    "дубай": "Asia/Dubai",
    "paris": "Europe/Paris",
    "париж": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "берлин": "Europe/Berlin",
    "istanbul": "Europe/Istanbul",
    "стамбул": "Europe/Istanbul",
    "bangkok": "Asia/Bangkok",
    "бангкок": "Asia/Bangkok",
    "singapore": "Asia/Singapore",
    "сингапур": "Asia/Singapore",
    "seoul": "Asia/Seoul",
    "сеул": "Asia/Seoul",
    "sydney": "Australia/Sydney",
    "сидней": "Australia/Sydney",
    "toronto": "America/Toronto",
    "торонто": "America/Toronto",
    "mumbai": "Asia/Kolkata",
    "мумбаи": "Asia/Kolkata",
    "cairo": "Africa/Cairo",
    "каир": "Africa/Cairo",
    "rome": "Europe/Rome",
    "рим": "Europe/Rome",
    "madrid": "Europe/Madrid",
    "мадрид": "Europe/Madrid",
    "amsterdam": "Europe/Amsterdam",
    "амстердам": "Europe/Amsterdam",
    "warsaw": "Europe/Warsaw",
    "варшава": "Europe/Warsaw",
    "prague": "Europe/Prague",
    "прага": "Europe/Prague",
    "vienna": "Europe/Vienna",
    "вена": "Europe/Vienna",
    "helsinki": "Europe/Helsinki",
    "хельсинки": "Europe/Helsinki",
    "lisbon": "Europe/Lisbon",
    "лиссабон": "Europe/Lisbon",
    "athens": "Europe/Athens",
    "афины": "Europe/Athens",
    "chicago": "America/Chicago",
    "buenos aires": "America/Argentina/Buenos_Aires",
    "mexico city": "America/Mexico_City",
    "hong kong": "Asia/Hong_Kong",
    "гонконг": "Asia/Hong_Kong",
    "jakarta": "Asia/Jakarta",
    "джакарта": "Asia/Jakarta",
    "tehran": "Asia/Tehran",
    "тегеран": "Asia/Tehran",
    "riyadh": "Asia/Riyadh",
    "эр-рияд": "Asia/Riyadh",
    "auckland": "Pacific/Auckland",
    "окленд": "Pacific/Auckland",
}


def _format_offset(td: timedelta) -> str:
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    if minutes:
        return f"UTC{sign}{hours}:{minutes:02d}"
    return f"UTC{sign}{hours}"


@dataclass(frozen=True)
class LocalTime:
    label: str
    time: str
    offset: str


def local_time(dt: datetime, label: str) -> LocalTime:
    return LocalTime(label, dt.strftime("%d.%m.%Y %H:%M:%S"), _format_offset(dt.utcoffset()))


def utc_now() -> LocalTime:
    return local_time(datetime.now(timezone.utc), "UTC")


def time_by_offset(offset_str: str) -> LocalTime | None:
    s = offset_str.strip()
    if ":" in s:
        parts = s.replace("+", "").split(":")
        hours, minutes = int(parts[0]), int(parts[1])
        if s.startswith("-"):
            minutes = -minutes
    else:
        hours = int(s)
        minutes = 0
    delta = timedelta(hours=hours, minutes=minutes)
    if not timedelta(hours=-12) <= delta <= timedelta(hours=14):
        return None
    tz = timezone(delta)
    return local_time(datetime.now(tz), _format_offset(tz.utcoffset(None)))


def time_by_city(city: str) -> LocalTime | None:
    name = CITY_TIMEZONES.get(city.lower())
    if name is None:
        return None
    tz = ZoneInfo(name)
    return local_time(datetime.now(tz), f"{city.title()} ({name})")


class UnknownCity(ValueError):
    pass


def lookup_time(query: str) -> LocalTime:
    query = query.strip()
    if not query:
        return utc_now()
    if OFFSET_RE.fullmatch(query):
        result = time_by_offset(query)
        if result is None:
            raise ValueError("Некорректное смещение (от -12 до +14)")
        return result
    result = time_by_city(query)
    if result is None:
        raise UnknownCity(f"Город «{query}» не найден")
    return result
