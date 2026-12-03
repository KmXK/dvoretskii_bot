from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import blake2b
from math import log2

from steward.data.models.feature_request import FeatureRequestStatus
from steward.features.recap.activity import ACTION_FORMS, Activity, Ideas, PeerRank

MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
MONTH_NAMES = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split()
WEEKDAYS = "Понедельник Вторник Среда Четверг Пятница Суббота Воскресенье".split()
TITLES = {"chat": "Голос чата", "reaction": "Без лишних слов",
          "callback": "В одно касание", "message_edited": "Последний штрих"}
RANK_LABELS = {"chat": "по сообщениям", "reaction": "по реакциям", "callback": "по нажатиям",
               "message_edited": "по правкам", "download": "по скачиваниям"}


@dataclass(frozen=True)
class Fact:
    value: str
    label: str


@dataclass(frozen=True)
class Story:
    kind: str
    title: str
    fact: Fact | None = None
    detail: str = ""
    rows: tuple[tuple[str, int], ...] = ()
    months: tuple[int, ...] = ()
    highlights: tuple[Fact, ...] = ()
    rank: PeerRank | None = None
    details: tuple[Fact, ...] = ()
    chart: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Candidate:
    story: Story
    topic: str
    score: float


def number(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def _noun(count: int, forms: tuple[str, str, str]) -> str:
    if 11 <= count % 100 <= 14:
        return forms[2]
    if count % 10 == 1:
        return forms[0]
    return forms[1] if 2 <= count % 10 <= 4 else forms[2]


def _date(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def _select(candidates: list[Candidate]) -> list[Story]:
    # Pick five to eight facts. A second card about the same topic has to
    # compete with the best unused topic, especially on the share poster.
    selected: list[Candidate] = []
    topics = Counter()
    while candidates and len(selected) < 8:
        def relevance(item: Candidate) -> float:
            return item.score - 15 * topics[item.topic]

        best = max(candidates, key=relevance)
        if len(selected) >= 5 and relevance(best) < 62:
            break
        candidates.remove(best)
        selected.append(best)
        topics[best.topic] += 1

    highlights = []
    used_topics = set()
    for item in selected:
        if item.topic not in used_topics:
            highlights.append(item.story.fact)
            used_topics.add(item.topic)
        if len(highlights) == 3:
            break
    return [Story("cover", "Твой год\nв Дворецком"), *(item.story for item in selected),
            Story("summary", "Мой год", highlights=tuple(highlights))]


def build_stories(activity: Activity, ideas: Ideas, rank: PeerRank | None = None, *,
                  group: bool = True, user_id: int | None = None) -> list[Story]:
    days = sorted(activity.days.keys() | activity.download_days.keys() | ideas.days.keys())
    if not days:
        return []

    candidates = []

    def add(kind, topic, score, title, value, label, detail="", *, rows=(), months=(), peer_rank=None, details=(), chart=()):
        if user_id is not None:
            key = f"{days[0].year}/{user_id}/{kind}".encode()
            score += blake2b(key, digest_size=1).digest()[0] / 255 * 24 - 12
        candidates.append(Candidate(Story(kind, title, Fact(value, label), detail, rows, months, rank=peer_rank,
                                          details=details, chart=tuple(chart)), topic, score))

    if activity.actions:
        kind = max(TITLES, key=activity.actions.__getitem__)
        count = activity.actions[kind]
        share = round(100 * count / activity.actions.total())
        add("action", "chat", 78 + min(12, log2(count)), TITLES[kind], number(count),
            _noun(count, ACTION_FORMS[kind]), f"{share}% твоих действий в чате")
        if sum(n >= 2 for n in activity.actions.values()) >= 2:
            labels = {"chat": "Сообщения", "reaction": "Реакции", "callback": "Нажатия", "message_edited": "Правки"}
            chart = [(labels[k], activity.actions[k]) for k in labels if activity.actions[k]]
            add("mix", "chat", 74 + (100-share)*.35, "Из чего сложился год", number(activity.actions.total()),
                "действий в чате", chart=sorted(chart, key=lambda row: -row[1]))
    if activity.downloads:
        total = activity.downloads.total()
        ordered = sorted(activity.downloads.items(), key=lambda item: (-item[1], item[0]))
        by_month = Counter()
        for day, amount in activity.download_days.items():
            by_month[day.month] += amount
        download_months = [(label, by_month[i]) for i, label in enumerate(
            "янв фев мар апр май июн июл авг сен окт ноя дек".split(), 1)]
        add("downloads", "media", 70 + min(29, 4 * log2(total)), "В твоей коллекции", number(total),
            _noun(total, ("скачивание", "скачивания", "скачиваний")) + " по ссылкам", rows=tuple(ordered[:3]), chart=download_months)
        source, count = ordered[0]
        if source != "Другие источники" and (len(ordered) == 1 or count > ordered[1][1]):
            add("source", "media", 72 + 12 * count / total, "Твой главный источник", source,
                "твой источник медиа", f"Доля скачиваний — {count / total:.0%}", chart=((source, count), ("Всего", total)))

        if len(activity.download_days) >= 3:
            day = max(sorted(activity.download_days), key=activity.download_days.__getitem__)
            high = activity.download_days[day]
            if high >= 2:
                add("media_peak", "media", 77 + min(12, 3*log2(high)), "Улов за день", number(high),
                    _noun(high, ("скачивание", "скачивания", "скачиваний")) + " за день", _date(day))

    if (total := ideas.days.total()):
        label = _noun(total, ("предложение", "предложения", "предложений"))
        add("ideas", "ideas", 69 + min(24, 5 * log2(total)), "Есть идея!", number(total), f"{label} для Дворецкого")
        done = ideas.statuses[FeatureRequestStatus.DONE]
        if done:
            add("shipped", "ideas", 95, "Из идеи в функцию", f"{done} из {total}",
                "твоих предложений выполнено")
        elif total == 1 and ideas.statuses:
            status = next(iter(ideas.statuses))
            names = {FeatureRequestStatus.OPEN: "На рассмотрении", FeatureRequestStatus.DENIED: "Отклонено",
                     FeatureRequestStatus.IN_PROGRESS: "В работе", FeatureRequestStatus.TESTING: "На проверке"}
            add("status", "progress", 73, "Судьба идеи", names[status], "статус твоего предложения")
        if ideas.votes:
            average = f"{ideas.votes / total:.1f}".removesuffix(".0").replace(".", ",")
            details = [Fact(number(total), "Предложений"), Fact(average, "Голосов на идею"),
                       Fact(number(len(ideas.days)), "Дней с идеями")]
            if ideas.statuses:
                details.append(Fact(number(done), "Выполнено идей"))
            add("votes", "community", 74 + min(18, 3 * log2(ideas.votes)), "Тебя поддержали", number(ideas.votes),
                _noun(ideas.votes, ("голос", "голоса", "голосов")) + " за твои идеи", "Голоса других пользователей",
                details=tuple(details))

    if rank:
        scope = "в этом чате" if group else "у Дворецкого"
        info = "Среди участников с такой активностью за год"
        if rank.tied > 1:
            info = f"Участников с таким же результатом, включая тебя — {rank.tied}"
        add("peers", "peers", 79 + 19 * (rank.people - rank.place) / (rank.people - 1), "В одной лиге",
            f"№ {rank.place} из {rank.people}", RANK_LABELS[rank.category] + " " + scope,
            info, peer_rank=rank)

    count = len(days)
    add("days", "attendance", 52 + min(34, 5 * log2(count)), "На связи", number(count),
        _noun(count, ("активный день", "активных дня", "активных дней")))
    add("first", "debut", 55, "С этого всё началось", _date(days[0]), "первая активность года")

    weekdays = Counter(day.weekday() for day in days)
    weekday = max(sorted(weekdays), key=weekdays.__getitem__)
    visits = weekdays[weekday]
    tied = list(weekdays.values()).count(visits) > 1
    add("weekday", "rhythm", 45 + min(35, visits * 2), "Ритм недели", WEEKDAYS[weekday],
        "один из самых активных дней недели" if tied else "твой самый активный день недели",
        f"Дней на связи в этот день недели — {visits}")

    months = Counter(day.month for day in days)
    month = max(sorted(months), key=months.__getitem__)
    tied = list(months.values()).count(months[month]) > 1
    add("month", "season", 48 + min(35, len(months) * 4), "Твой сезон", MONTH_NAMES[month - 1],
        "один из пиков по активным дням" if tied else "пик по активным дням",
        f"Дней на связи за месяц — {months[month]}", months=tuple(months[m] for m in range(1, 13)))

    if count >= 5:
        weekends = weekdays[5] + weekdays[6]
        chart = tuple(zip(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"), (weekdays[i] for i in range(7))))
        if weekends * 2 >= count or weekends == 0:
            focus = weekends if weekends else count
            add("week_split", "rhythm", 84, "Выходные на связи" if weekends else "В будни",
                f"{focus / count:.0%}", "активных дней пришлось на " + ("выходные" if weekends else "будни"),
                chart=chart)
        weeks = Counter(day - timedelta(days=day.weekday()) for day in days)
        if len(weeks) >= 3:
            add("weeks", "attendance", 67 + min(18, len(weeks)/2), "Неделя за неделей", number(len(weeks)),
                _noun(len(weeks), ("неделя с активностью", "недели с активностью", "недель с активностью")))
        if count >= 10:
            milestone = max(n for n in (10, 25, 50, 100, 200, 300) if n <= count)
            add("milestone", "debut", 76 + 3*log2(milestone/10), "Отметка в календаре",
                _date(days[milestone - 1]), f"твой {milestone}-й активный день года")
    if len(activity.days) >= 8:
        by_week = Counter()
        for day, amount in activity.days.items():
            by_week[day - timedelta(days=day.weekday())] += amount
        if len(by_week) >= 3:
            best = max(sorted(by_week), key=by_week.__getitem__)
            high = by_week[best]
            week_chart = [(label, activity.days[best + timedelta(days=i)])
                          for i, label in enumerate(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"))]
            add("best_week", "record", 67 + min(20, high * len(by_week) / activity.days.total() * 5),
                "Неделя на максимуме", number(high), "действий за рекордную неделю",
                f"{_date(max(best, days[0]))} — {_date(min(best + timedelta(days=6), days[-1]))}", chart=week_chart)
    if count > 1:
        run_start = best_start = best_end = days[0]
        for previous, day in zip(days, days[1:]):
            if (day - previous).days > 1:
                run_start = day
            if day - run_start > best_end - best_start:
                best_start, best_end = run_start, day
        length = (best_end - best_start).days + 1
        if length >= 3:
            add("streak", "streak", 78 + min(18, length), "День за днём", number(length),
                _noun(length, ("день", "дня", "дней")) + " подряд на связи", f"{_date(best_start)} — {_date(best_end)}")
        before, after = max(zip(days, days[1:]), key=lambda pair: pair[1] - pair[0])
        pause = (after - before).days - 1
        if pause >= 14:
            add("return", "comeback", 69 + min(15, pause / 7), "Снова здесь", _date(after),
                "возвращение после паузы", f"Дней между выходами на связь — {pause}")

    if len(activity.days) > 1:
        peak = max(sorted(activity.days), key=activity.days.__getitem__)
        high = activity.days[peak]
        average = activity.days.total() / len(activity.days)
        add("peak", "record", 62 + min(27, 8 * high / average), "На пике", number(high),
            "действий за рекордный день", f"{_date(peak)} · Обычно за активный день — {average:.1f}".replace(".", ","))

    return _select(candidates)
