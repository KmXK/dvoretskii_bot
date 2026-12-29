import re
from datetime import timezone
from typing import Literal

from steward.delayed_action.assistant import AssistantTask
from steward.delayed_action.reminder import ReminderGenerator
from steward.helpers.memory import future, topic_of
from steward.helpers.reminder_time import MINSK
from steward.helpers.tg_update_helpers import get_message

Kind = Literal["poll", "debts", "summary", "crypto", "rate", "tasks", "prompt", "web"]
Frequency = Literal["daily", "weekly", "weekdays", "hourly"]
LABELS = {"poll": "Анонимный опрос", "debts": "Личные долги", "summary": "Итоги чата", "crypto": "Криптовалюта", "rate": "Курс валют",
          "tasks": "Открытые задачи", "web": "Поиск в интернете", "prompt": "Текстовый запрос"}
REPEAT = {"daily": "ежедневно", "weekly": "раз в неделю", "weekdays": "по будням", "hourly": "каждый час"}


def jobs(ctx):
    topic = topic_of(get_message(ctx.update))
    return [j for j in ctx.repository.db.delayed_actions if isinstance(j, AssistantTask)
            and j.chat_id == ctx.chat_id and j.topic == topic]


def describe(job):
    at = job.generator.next_fire.astimezone(MINSK)
    trigger = f" · один раз при {job.change:+g}% от первой проверки" if job.change else ""
    return f"{LABELS[job.kind]} · {job.task}\n{REPEAT[job.frequency]} с {at:%d.%m.%Y %H:%M} по Минску{trigger}"


def poll_items(question, options):
    choices = [item.strip() for item in options.split("|")]
    if not 1 <= len(question.strip()) <= 300 or not 2 <= len(choices) <= 10 or (
        not all(1 <= len(choice) <= 100 for choice in choices)
        or len({choice.casefold() for choice in choices}) != len(choices)
    ):
        raise ValueError("Нужны вопрос до 300 знаков и 2–10 разных вариантов до 100 знаков.")
    return choices


def prepare(ctx, kind, task, when, frequency, change):
    if not task.strip() or len(task) > 400:
        raise ValueError("Опиши задачу в пределах 400 знаков.")
    if (change and (kind != "crypto" or not 0.1 <= abs(change) <= 10000)) or (
        frequency == "hourly" and not change
    ):
        raise ValueError("Почасовая проверка возможна только для разового уведомления о цене криптовалюты.")
    task = task.strip()
    if kind == "poll":
        question, _, answers = task.partition("|")
        poll_items(question, answers)
    if kind == "debts" and ctx.user_id != ctx.chat_id:
        raise ValueError("Сводки по личным долгам можно получать только в личке.")
    if kind in ("crypto", "rate"):
        task = task.upper()
        pattern = r"[A-Z0-9]{1,20}" if kind == "crypto" else r"[A-Z]{3}/[A-Z]{3}"
        if not re.fullmatch(pattern, task):
            raise ValueError("Для криптовалюты укажи тикер, для курса пару вида USD/BYN.")
    if kind == "web" and re.search(r"@|t\.me/|tg://|\n", task, re.I):
        raise ValueError("Исключи данные участников и ссылки на переписку.")
    at = future(when).astimezone(timezone.utc)
    interval = {"weekly": 604800, "hourly": 3600}.get(frequency, 86400)
    gen = ReminderGenerator(at, interval, days=list(range(5)) if frequency == "weekdays" else None)
    gen.skip_to_allowed_day()
    db = ctx.repository.db
    existing = [j for j in db.delayed_actions if isinstance(j, AssistantTask)]
    if (sum(j.user_id == ctx.user_id for j in existing) >= 5
            or sum(j.chat_id == ctx.chat_id for j in existing) >= 10):
        raise ValueError("Лимит расписаний — пять на автора и десять на чат.")
    msg = get_message(ctx.update)
    job = AssistantTask(gen, db.next_schedule_id, ctx.chat_id, ctx.user_id, topic_of(msg),
                        kind, task, frequency, msg.id, change)
    if not job.allowed(ctx.repository):
        raise ValueError("Эта функция отключена в чате.")
    if any((j.user_id, j.kind, j.task, j.frequency, j.change, j.generator.next_fire) ==
           (job.user_id, kind, task, frequency, change, gen.next_fire) for j in jobs(ctx)):
        raise ValueError("Такое расписание уже есть.")
    return job


def cancellable(ctx, id):
    for job in jobs(ctx):
        if job.id == id and (job.user_id == ctx.user_id or ctx.request_cache.get("chat_manager")
                             or ctx.repository.is_chat_admin(ctx.user_id, ctx.chat_id)):
            return job
    raise ValueError("Расписание не найдено или нет прав на отмену.")
