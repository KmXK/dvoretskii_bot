import logging
import re
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from time import monotonic
from uuid import uuid4

from steward.delayed_action.reminder import CompletedReminder, ReminderDelayedAction, ReminderGenerator
from steward.framework import Feature, FeatureContext, Keyboard, on_callback, on_message
from steward.helpers import reminder_ai
from steward.helpers.ai_address import BUTLER_ADDRESS
from steward.helpers.media import picture
from steward.helpers.reminder_request import describe_reminder, next_reminder_id, parse_reminder_request
from steward.helpers.reminder_time import MINSK

logger = logging.getLogger(__name__)
SUMMARY_REQUEST = re.compile(r"(?:что (?:мы |вы )?решили|(?:подведи |собери )?(?:итог|итоги|договорённости))\s*[?!.]*", re.I)
_REMIND = re.compile(r"напомни(?:те)?\b", re.I)
_TIME_LABELS = {"09:00": "Утром · 09:00", "13:00": "Днём · 13:00", "19:00": "Вечером · 19:00"}


@dataclass
class Draft:
    chat_id: int
    user_id: int
    source_id: int
    context: str = ""
    turns: list[str] = field(default_factory=list)
    target: ReminderDelayedAction | CompletedReminder | None = None
    version: tuple = ()
    delivery_id: int | None = None
    generator: ReminderGenerator | None = None
    text: str = ""
    choices: list[str] = field(default_factory=list)
    card_id: int | None = None
    mode: str = ""
    expires: float = 0


def version(reminder):
    if isinstance(reminder, ReminderDelayedAction):
        return reminder.text, replace(reminder.generator)
    return (reminder.text,)


class ReminderDialogue(Feature):
    def __init__(self):
        super().__init__()
        self.drafts: dict[str, Draft] = {}
        self.forwards = deque(maxlen=256)

    def _remember(self, draft, mode):
        now = monotonic()
        self.drafts = {k: d for k, d in self.drafts.items() if d.expires > now}
        if len(self.drafts) >= 200:
            self.drafts.pop(next(iter(self.drafts)))
        key = uuid4().hex[:12]
        draft.turns = draft.turns[:1] + draft.turns[1:][-10:]
        draft.card_id = None
        draft.mode = mode
        draft.expires = now + 1800
        self.drafts[key] = draft
        return key

    def _button(self, label, key, action):
        return self.cb("remind:draft").button(label, key=key, action=action)

    def _records(self, ctx):
        return (r for group in (ctx.repository.db.delayed_actions, ctx.repository.db.completed_reminders)
                for r in group if isinstance(r, (ReminderDelayedAction, CompletedReminder)) and r.chat_id == ctx.chat_id)

    async def _receipt(self, ctx, reminder):
        sent = await ctx.reply(
            f"✅ Напомню {describe_reminder(reminder.generator, reminder.text)}\n\nНапоминание №{reminder.id}",
            markdown=False,
        )
        if sent:
            reminder.confirmation_message_id = sent.message_id
            await ctx.repository.save()

    async def store_reminder(self, ctx, generator, text, source_id, *, receipt=True):
        db = ctx.repository.db
        reminder = ReminderDelayedAction(
            id=next_reminder_id(db.delayed_actions, db.completed_reminders), chat_id=ctx.chat_id,
            user_id=ctx.user_id, text=text, created_at=datetime.now(timezone.utc),
            generator=generator, source_message_id=source_id,
        )
        db.delayed_actions.append(reminder)
        await ctx.repository.save()
        if receipt:
            await self._receipt(ctx, reminder)
        return reminder

    @on_callback("remind:snooze", schema="<delay:literal[10|day]>|<rid:int>")
    async def snooze(self, ctx: FeatureContext, delay: str, rid: int):
        message = ctx.callback_query.message
        reminder = next((r for r in self._records(ctx)
                         if r.id == rid and r.delivery_message_id == message.message_id), None)
        if not reminder or reminder.user_id != ctx.user_id:
            await ctx.toast("Кнопка уже использована или доступна автору напоминания.")
            return
        now = datetime.now(MINSK)
        if delay == "day":
            clock = message.date.astimezone(MINSK).time().replace(second=0, microsecond=0)
            at = datetime.combine(now.date() + timedelta(days=1), clock, MINSK)
        else:
            at = now + timedelta(minutes=10)
        reminder.delivery_message_id = None
        await self.store_reminder(ctx, ReminderGenerator(at.astimezone(timezone.utc)), reminder.text,
                                  reminder.source_message_id or message.message_id)
        await ctx.edit()
        await ctx.toast("Отложено")

    @staticmethod
    def has_poster(message):
        return picture(message) is not None

    def _forward_batch(self, ctx):
        scope = (ctx.chat_id, ctx.user_id, ctx.message.message_thread_id)
        cutoff = monotonic() - 600
        return sorted({mid: body for at, who, mid, body in self.forwards
                       if at > cutoff and who == scope and mid < ctx.message.message_id}.items())[-12:]

    @staticmethod
    def _excerpt(message):
        origin = message.forward_origin
        sender = getattr(origin, "sender_user", None) if origin else message.from_user
        author = (getattr(sender, "full_name", None) or getattr(origin, "sender_user_name", None)
                  or getattr(getattr(origin, "chat", None), "title", None) or "Источник")
        date = origin.date if origin else message.date
        stamp = date.astimezone(MINSK).strftime("%d.%m.%Y") if isinstance(date, datetime) else ""
        return f"{author} ({stamp}): {(message.text or message.caption or '')[:1400]}"

    @on_message
    async def reminder_reply(self, ctx):
        message = ctx.message
        if not message:
            return False
        raw = (message.text or message.caption or "").strip()
        if message.forward_origin:
            if raw:
                scope = (ctx.chat_id, ctx.user_id, message.message_thread_id)
                self.forwards.append((monotonic(), scope, message.message_id, self._excerpt(message)))
            return False
        if not raw or raw.startswith("/"):
            return False
        source = message.reply_to_message
        if source and source.from_user and source.from_user.id == ctx.bot.id:
            for key, draft in list(self.drafts.items()):
                if draft.chat_id == ctx.chat_id and draft.card_id == source.message_id and draft.mode != "item":
                    if draft.user_id != ctx.user_id:
                        await ctx.reply("Уточнить это напоминание может его автор.")
                    elif draft.expires <= monotonic():
                        await ctx.reply("Черновик устарел. Начни с «Дворецкий, напомни…».")
                    else:
                        self.drafts.pop(key)
                        await self._interpret(ctx, draft, raw)
                    return True
            for r in self._records(ctx):
                delivery = r.delivery_message_id == source.message_id
                receipt = getattr(r, "confirmation_message_id", None) == source.message_id
                if isinstance(r, ReminderDelayedAction) and not r.confirmation_message_id:
                    receipt = source.text == f"✅ Напомню {describe_reminder(r.generator, r.text)}\n\nНапоминание №{r.id}"
                if not (delivery or receipt):
                    continue
                if r.user_id != ctx.user_id:
                    await ctx.reply("Изменить это напоминание может его автор.")
                    return True
                draft = Draft(ctx.chat_id, ctx.user_id, r.source_message_id or source.message_id,
                              target=r, version=version(r), delivery_id=source.message_id if delivery else None)
                previous = source.date.astimezone(MINSK).strftime("%d.%m.%Y %H:%M") if delivery else describe_reminder(r.generator, r.text)
                draft.context = f"Поправка к напоминанию. Предыдущее расписание: {previous}. Текст: {r.text}"
                return await self._interpret(ctx, draft, raw)
            if (source.text or "").startswith(("🕒 Уточнение", "🔔 Черновик")):
                await ctx.reply("Этот черновик закрыт. Ответь на последнее сообщение или начни новое напоминание.")
                return True
        if ctx.chat_id > 0 and not source and not BUTLER_ADDRESS.match(raw):
            questions = [(k, d) for k, d in self.drafts.items() if d.mode == "question" and d.card_id is not None
                         and d.chat_id == ctx.chat_id and d.user_id == ctx.user_id and d.expires > monotonic()]
            if len(questions) == 1 and not (_REMIND.match(raw) or SUMMARY_REQUEST.fullmatch(raw)):
                key, draft = questions[0]
                self.drafts.pop(key)
                return await self._interpret(ctx, draft, raw)
        if SUMMARY_REQUEST.fullmatch(raw) and (source or self._forward_batch(ctx)):
            return await self.summarize(ctx)
        if _REMIND.match(raw) and (ctx.chat_id > 0 or self.has_poster(source) or self.has_poster(message)):
            return await self.start_reminder(ctx, raw, source=source)
        return False

    async def start_reminder(self, ctx, request, *, source=None):
        message = ctx.message
        attachment = picture(message) or picture(source)
        draft = Draft(ctx.chat_id, ctx.user_id, (source or message).message_id)
        if source:
            draft.context = self._excerpt(source)
        if attachment:
            try:
                poster, events = await reminder_ai.read_poster(ctx, attachment)
            except Exception:
                logger.warning("Poster recognition failed", exc_info=True)
                return await self._question(ctx, draft, "Какие событие, дата и время указаны на афише?", [], request)
            draft.context += f"\nАфиша: {poster}"
            if len(events) > 1:
                question = "На афише несколько дат. О чём напомнить?\n" + "\n".join(events)
                return await self._question(ctx, draft, question, events, request)
        return await self._interpret(ctx, draft, request)

    async def _question(self, ctx, draft, question, choices, request=""):
        if request:
            draft.turns.append(request)
        draft.turns.append(f"Вопрос бота: {question}")
        draft.choices = choices
        key = self._remember(draft, "question")
        keyboard = Keyboard.column(*(self._button(_TIME_LABELS.get(s, s)[:60], key, str(i))
                                     for i, s in enumerate(choices)), self._button("Отмена", key, "cancel"))
        sent = await ctx.reply(f"🕒 Уточнение\n{question}\nОтветь на это сообщение.", keyboard=keyboard, markdown=False)
        draft.card_id = sent.message_id
        return True

    async def _interpret(self, ctx, draft, request):
        now = datetime.now(MINSK)
        draft.turns.append(request[:4096])
        evidence = {"source": draft.context, "dialogue": [draft.turns[0], *draft.turns[1:][-10:]]}
        try:
            result = await reminder_ai.ask_json(ctx.user_id, reminder_ai.schedule_prompt(now), evidence)
        except Exception:
            logger.warning("Reminder interpretation failed", exc_info=True)
            return await self._question(ctx, draft, "Не удалось разобрать запрос. Уточни время и текст или используй /remind завтра в 9 взять паспорт.", [])
        if result.get("route") is True and len(draft.turns) == 1 and not draft.target:
            return False
        if isinstance(question := result.get("question"), str) and question.strip():
            choices = result.get("choices")
            options = [s[:100] for s in choices if isinstance(s, str) and s.strip()][:5] if isinstance(choices, list) else []
            return await self._question(ctx, draft, question[:500], options)
        try:
            text = result["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 4000:
                raise ValueError
            event = None
            if result.get("event_at"):
                event = datetime.strptime(result["event_at"], "%d.%m.%Y %H:%M").replace(tzinfo=MINSK)
            lead = result.get("lead_minutes")
            if lead is not None:
                if event is None or type(lead) is not int or lead < 0:
                    raise ValueError
                fire = (event - timedelta(minutes=lead)).astimezone(timezone.utc)
                if fire <= now:
                    raise ValueError
                generator = ReminderGenerator(fire)
            else:
                generator, tail = parse_reminder_request(result["schedule"].strip() + " •", now)
                if tail != "•":
                    raise ValueError
            if isinstance(draft.target, ReminderDelayedAction) and not draft.delivery_id and not generator.interval_seconds:
                generator = replace(draft.target.generator, next_fire=generator.next_fire)
                generator.skip_to_allowed_day()
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
            return await self._question(ctx, draft, "Уточни будущую дату и время, например «завтра в 9».", [])
        if draft.target and result.get("edit_text") is not True:
            text = draft.target.text
        draft.generator, draft.text = generator, text.strip()
        summary = describe_reminder(generator, draft.text)
        if event:
            summary = f"Событие · {event:%d.%m.%Y в %H:%M}\nНапомню · {summary}"
        draft.turns.append(f"Предложение бота: {summary}")
        key = self._remember(draft, "preview")
        keyboard = Keyboard.row(self._button("Перенести" if draft.target else "✅ Напомнить", key, "save"),
                                self._button("Отмена", key, "cancel"))
        sent = await ctx.reply(f"🔔 Черновик\n{summary}\n\nМожно ответить поправкой.", keyboard=keyboard, markdown=False)
        draft.card_id = sent.message_id
        return True

    @on_callback("remind:draft", schema="<key:str>|<action:str>")
    async def draft_action(self, ctx, key, action):
        draft = self.drafts.get(key)
        if not draft or draft.expires <= monotonic():
            await ctx.toast("Черновик устарел")
            return
        if (draft.chat_id, draft.user_id, draft.card_id) != (ctx.chat_id, ctx.user_id, ctx.callback_query.message.message_id):
            await ctx.toast("Эта кнопка доступна автору запроса.")
            return
        if action == "cancel":
            self.drafts.pop(key)
            await ctx.edit("Отменено.", markdown=False)
            return
        if draft.mode == "question" and action in map(str, range(len(draft.choices))):
            reply = draft.choices[int(action)]
        elif draft.mode == "item" and action == "item":
            reply = "Напомни об этом пункте. Если срок не указан, спроси когда."
        elif draft.mode == "preview" and action == "save":
            reply = None
        else:
            await ctx.toast("Кнопка устарела")
            return
        self.drafts.pop(key)
        if reply:
            await ctx.toast()
            await self._interpret(ctx, draft, reply)
            return
        generator = draft.generator
        if generator.next_fire <= datetime.now(timezone.utc):
            await self._question(ctx, draft, "Это время уже прошло. На когда перенести?", [])
            return
        target = draft.target
        if target and (not any(r is target for r in self._records(ctx)) or version(target) != draft.version
                       or (draft.delivery_id and target.delivery_message_id != draft.delivery_id)):
            await ctx.edit("Напоминание уже изменилось. Открой /reminders.", markdown=False)
            return
        if target and not draft.delivery_id:
            target.generator, target.text = generator, draft.text
            await ctx.repository.save()
            await self._receipt(ctx, target)
        else:
            if target:
                target.delivery_message_id = None
            await self.store_reminder(ctx, generator, draft.text, draft.source_id)
        await ctx.edit("✅ Сохранено", markdown=False)

    async def summarize(self, ctx):
        batch = self._forward_batch(ctx)
        source = ctx.message.reply_to_message
        if source and (source.text or source.caption):
            if not any(mid == source.message_id for mid, _ in batch):
                batch = [(source.message_id, self._excerpt(source))]
        if not batch:
            await ctx.reply("Перешли сюда сообщения и напиши «что мы решили?». Можно также ответить на сообщение с перепиской.")
            return True
        try:
            result = await reminder_ai.ask_json(ctx.user_id, reminder_ai.SUMMARY_PROMPT,
                                               {str(i): body for i, (_, body) in enumerate(batch, 1)})
            items = result["items"]
            if not isinstance(items, list):
                raise ValueError
            lines, offers = [], []
            for item in items[:6]:
                idx, text = item["source"], item["text"]
                if type(idx) is not int or not 1 <= idx <= len(batch) or not isinstance(text, str) or not text.strip():
                    raise ValueError
                lines.append(f"{len(lines) + 1}. {text[:450]}")
                if item.get("action") is True:
                    mid, body = batch[idx - 1]
                    draft = Draft(ctx.chat_id, ctx.user_id, mid, context=f"Пункт: {text[:450]}\nИсточник: {body}")
                    offers.append((len(lines), draft))
        except Exception:
            logger.warning("Agreement summary failed", exc_info=True)
            await ctx.reply("Не удалось собрать итог. Попробуй ещё раз.")
            return True
        buttons = [self._button(f"Напомнить · {index}", self._remember(draft, "item"), "item")
                   for index, draft in offers]
        sent = await ctx.reply("Что решили\n\n" + "\n".join(lines) if lines else "В пересланных сообщениях нет договорённостей.",
                               keyboard=Keyboard.column(*buttons) if buttons else None, markdown=False)
        used = {mid for mid, _ in batch}
        scope = (ctx.chat_id, ctx.user_id, ctx.message.message_thread_id)
        self.forwards = deque((entry for entry in self.forwards if entry[1] != scope or entry[2] not in used),
                              maxlen=self.forwards.maxlen)
        for _, draft in offers:
            draft.card_id = sent.message_id
        return True
