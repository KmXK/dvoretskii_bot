import datetime
from dataclasses import dataclass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from steward.delayed_action.base import DelayedAction
from steward.delayed_action.context import DelayedActionContext
from steward.delayed_action.generators.base import Generator, next_periodic_fire
from steward.helpers.class_mark import class_mark
from steward.helpers.reminder_time import MINSK
from steward.helpers.tg_update_helpers import split_long_message


@dataclass
@class_mark("generator/reminder")
class ReminderGenerator(Generator):
    next_fire: datetime.datetime
    interval_seconds: int | None = None
    repeat_remaining: int | None = None
    days: list[int] | None = None

    def get_next(self, now: datetime.datetime):
        if self.next_fire.tzinfo is None:
            self.next_fire = self.next_fire.replace(tzinfo=datetime.timezone.utc)
        if self.interval_seconds:
            next_fire = next_periodic_fire(self.next_fire, now, datetime.timedelta(seconds=self.interval_seconds))
            if next_fire != self.next_fire:
                self.next_fire = next_fire
                self.skip_to_allowed_day()
        return self.next_fire

    def skip_to_allowed_day(self):
        if not self.days:
            return
        while self.next_fire.astimezone(MINSK).weekday() not in self.days:
            self.next_fire += datetime.timedelta(days=1)


@dataclass
@class_mark("delayed_action/reminder")
class ReminderDelayedAction(DelayedAction):
    id: int
    chat_id: int
    user_id: int
    text: str
    created_at: datetime.datetime
    generator: ReminderGenerator
    fired_count: int = 0
    source_message_id: int | None = None
    confirmation_message_id: int | None = None
    delivery_message_id: int | None = None

    async def execute(self, context: DelayedActionContext):
        parts = split_long_message(f"🔔 {self.text}")
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton("Через 10 минут", callback_data=f"remind:snooze|10|{self.id}"),
            InlineKeyboardButton("Завтра в это же время", callback_data=f"remind:snooze|day|{self.id}"),
        ]])
        for index, part in enumerate(parts):
            sent = await context.bot.send_message(
                self.chat_id, part,
                reply_to_message_id=self.source_message_id,
                allow_sending_without_reply=True,
                reply_markup=markup if index == len(parts) - 1 else None,
            )
        self.delivery_message_id = sent.message_id
        self.fired_count += 1

        gen = self.generator
        if gen.interval_seconds and (gen.repeat_remaining is None or gen.repeat_remaining > 1):
            gen.next_fire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=gen.interval_seconds)
            gen.skip_to_allowed_day()
            if gen.repeat_remaining is not None:
                gen.repeat_remaining -= 1
            await context.repository.save()
        else:
            context.repository.db.delayed_actions.remove(self)
            context.repository.db.completed_reminders.append(CompletedReminder(
                id=self.id,
                chat_id=self.chat_id,
                user_id=self.user_id,
                text=self.text,
                created_at=self.created_at,
                completed_at=datetime.datetime.now(datetime.timezone.utc),
                fired_count=self.fired_count,
                delivery_message_id=self.delivery_message_id,
                source_message_id=self.source_message_id,
            ))
            await context.repository.save()


@dataclass
@class_mark("reminder/completed")
class CompletedReminder:
    id: int
    chat_id: int
    user_id: int
    text: str
    created_at: datetime.datetime
    completed_at: datetime.datetime
    fired_count: int = 1
    delivery_message_id: int | None = None
    source_message_id: int | None = None
