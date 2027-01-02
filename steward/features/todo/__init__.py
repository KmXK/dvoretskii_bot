from typing import Literal

from steward.data.models.reward import Reward
from steward.features.todo.service import Todos
from steward.framework import (
    CommandInput,
    INITIATOR_ONLY,
    Feature,
    FeatureContext,
    Keyboard,
    ask,
    collection,
    on_callback,
    paginated,
    subcommand,
    tool,
    wizard,
)
from steward.helpers.emoji import extract_emoji, format_reward_html
from steward.helpers.formats import format_lined_list
from steward.helpers.tg_update_helpers import get_message
from steward.helpers.validation import check, try_get, validate_message_text


class TodoFeature(Feature):
    command = "todo"
    description = "События / задачи в чате"
    help_examples = [
        "«добавь в туду купить молоко» → /todo купить молоко",
        "«отметь задачу 3 выполненной» → /todo done 3",
        "«удали задачу 5» → /todo remove 5",
        "«покажи список дел» → /todo",
    ]

    rewards = collection("rewards")

    @staticmethod
    def _tasks(ctx):
        return Todos(ctx.repository, {ctx.chat_id})

    @tool(status="Смотрю задачи…")
    async def todo_list(self, ctx, status: Literal["open", "done", "all"] = "open", query: str = ""):
        """Задачи текущего чата с номерами, фильтром по состоянию и фрагменту текста."""
        return [
            {"id": t.id, "text": t.text, "done": t.is_done}
            for t in self._tasks(ctx).list(include_done=status != "open")
            if (status != "done" or t.is_done) and query.casefold() in t.text.casefold()
        ]

    @tool(confirm="Добавить задачу «{text}»?")
    async def todo_add(self, ctx, text: str):
        """Добавить задачу в текущий чат."""
        todo = await self._tasks(ctx).add(text)
        return f"Событие добавлено (id: {todo.id})"

    def _task_label(self, ctx, id):
        todo = self._tasks(ctx).get(id)
        if todo is None:
            raise ValueError("Событие не найдено")
        return f"№{id} «{todo.text}»"

    def _confirm_done(self, ctx, id):
        return f"Завершить задачу {self._task_label(ctx, id)}?"

    @tool(confirm=_confirm_done)
    async def todo_done(self, ctx, id: int):
        """Завершить задачу текущего чата по номеру."""
        todo, changed = await self._tasks(ctx).set_done(id, True)
        if todo is None:
            return "Событие не найдено"
        return f'Событие "{todo.text}" завершено!' if changed else "Событие уже завершено"

    def _confirm_remove(self, ctx, id):
        return f"Удалить задачу {self._task_label(ctx, id)}?"

    @tool(confirm=_confirm_remove)
    async def todo_remove(self, ctx, id: int):
        """Удалить задачу текущего чата по номеру."""
        todo = await self._tasks(ctx).remove(id)
        return f'Событие "{todo.text}" удалено' if todo else "Событие не найдено"

    @subcommand("", description="Список")
    @subcommand("list", description="Список")
    async def list_default(self, ctx: FeatureContext, _content: CommandInput):
        await self.paginate(ctx, "todos", metadata=str(ctx.chat_id))

    @subcommand("done <id:int>", description="Отметить выполненным")
    async def done(self, ctx: FeatureContext, _content: CommandInput, id: int):
        todo, changed = await self._tasks(ctx).set_done(id, True)
        if not changed:
            await ctx.reply("Событие уже завершено" if todo else "Событие не найдено")
            return
        kb = Keyboard.row(
            self.cb("todo:reward").button("Да",  answer="yes", todo_id=id, initiator=ctx.user_id),
            self.cb("todo:reward").button("Нет", answer="no",  todo_id=id, initiator=ctx.user_id),
        )
        await ctx.reply(
            f'Событие "{todo.text}" завершено!\n\nХотите добавить достижение?',
            keyboard=kb,
            markdown=False,
        )

    @subcommand("remove <id:int>", description="Удалить")
    async def remove(self, ctx: FeatureContext, _content: CommandInput, id: int):
        await ctx.reply(await self.todo_remove(ctx, id), markdown=False)

    @subcommand("<text:rest>", description="Добавить событие", catchall=True)
    async def add(self, ctx: FeatureContext, _content: CommandInput, text: str):
        await ctx.reply(await self.todo_add(ctx, text))

    @on_callback(
        "todo:reward",
        schema="<answer:literal[yes|no]>|<todo_id:int>|<initiator:int>",
        access=INITIATOR_ONLY,
    )
    async def on_reward(
        self, ctx: FeatureContext, answer: str, todo_id: int, initiator: int
    ):
        if answer == "no":
            await ctx.delete_or_clear_keyboard()
            return
        try:
            await ctx.callback_query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await self.start_wizard("todo:ask_reward", ctx, todo_id=todo_id)

    @paginated("todos", per_page=10, header="Список событий", parse_mode="HTML")
    def todos_page(self, ctx: FeatureContext, metadata: str):
        chat_id = int(metadata)
        if chat_id != ctx.chat_id:
            return [], (lambda batch: "Нет доступа к событиям другого чата"), None

        items = self._tasks(ctx).list()
        render = lambda batch: format_lined_list(
            items=[(t.id, t.text) for t in batch], delimiter=". "
        )
        return items, render

    @wizard(
        "todo:ask_reward",
        ask("reward_name", "Название достижения", validator=validate_message_text([])),
        ask("reward_emoji", "Эмоджи достижения", validator=extract_emoji),
        ask(
            "reward_users",
            "Кому присвоить? (username или id через пробел)",
            validator=validate_message_text([
                try_get(lambda t: t.split()),
                check(lambda ids: len(ids) > 0, "Укажите хотя бы одного пользователя"),
            ]),
        ),
    )
    async def on_wizard_done(self, ctx: FeatureContext, **state):
        emoji_data = state["reward_emoji"]
        reward = self.rewards.add(Reward(
            id=0,
            name=state["reward_name"],
            emoji=emoji_data["text"],
            custom_emoji_id=emoji_data["custom_emoji_id"],
        ))
        assigned = 0
        for identifier in state["reward_users"]:
            user = self._resolve_user(identifier, ctx.chat_id)
            if user is not None and reward.id not in user.reward_ids:
                user.reward_ids.append(reward.id)
                assigned += 1
        await self.rewards.save()
        message = get_message(ctx.update)
        await message.chat.send_message(
            f"Достижение {format_reward_html(reward)} создано и вручено ({assigned})",
            parse_mode="HTML",
        )

    def _resolve_user(self, identifier: str, chat_id: int):
        return self.repository.find_user_in_chat(identifier, chat_id)
