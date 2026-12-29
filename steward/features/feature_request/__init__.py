import datetime
import re
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from telegram import ReactionTypeEmoji

from steward.data.models.feature_request import (
    FeatureRequest,
    FeatureRequestStatus,
)
from steward.features.feature_request.service import STATUS_LABELS, can_edit, set_status, set_vote
from steward.framework import (
    Feature,
    FeatureContext,
    Keyboard,
    collection,
    on_reaction,
    paginated,
    subcommand,
    tool,
)
from steward.framework import text as tg
from steward.helpers.formats import format_lined_list
from steward.helpers.tg_update_helpers import get_from_user, get_message


_VOTE_EMOJIS = {"❤", "\U0001f44d", "\U0001f525"}


def _strip_variation(s: str) -> str:
    return s.replace("\ufe0f", "")


_PRIORITY_EMOJI = {1: "🔴", 2: "🟠", 3: "🟡", 4: "🔵", 5: "⚪"}


def _render_mentions(text: str) -> tg.Html:
    # Render @names as code so quoting a request does not ping the user.
    parts = re.split(r"(@[a-zA-Z0-9_]+)", text)
    return tg.join(*(tg.code(part) if i % 2 else part for i, part in enumerate(parts)))


class _Filter(Enum):
    ALL = 0
    DONE = 1
    DENIED = 2
    OPENED = 3
    IN_PROGRESS = 4
    TESTING = 5


_STATUS_FILTERS = {
    _Filter.ALL: lambda x: True,
    _Filter.DONE: lambda x: x.status == FeatureRequestStatus.DONE,
    _Filter.DENIED: lambda x: x.status == FeatureRequestStatus.DENIED,
    _Filter.OPENED: lambda x: x.status == FeatureRequestStatus.OPEN,
    _Filter.IN_PROGRESS: lambda x: x.status == FeatureRequestStatus.IN_PROGRESS,
    _Filter.TESTING: lambda x: x.status == FeatureRequestStatus.TESTING,
}


_STATUS_COMMANDS = {
    "done": (
        ["Фича-реквест уже выполнен", "Фича-реквест уже отклонён", None, None, None],
        FeatureRequestStatus.DONE,
    ),
    "deny": (
        ["Фича-реквест уже выполнен", "Фича-реквест уже отклонён", None, None, None],
        FeatureRequestStatus.DENIED,
    ),
    "reopen": (
        [None, None, "Фича-реквест и так открыт", None, None],
        FeatureRequestStatus.OPEN,
    ),
    "inprogress": (
        [None, None, None, "Фича-реквест уже в работе", None],
        FeatureRequestStatus.IN_PROGRESS,
    ),
    "testing": (
        [None, None, None, None, "Фича-реквест уже на тестировании"],
        FeatureRequestStatus.TESTING,
    ),
}


_FILTER_OPTIONS = [
    ("Все", _Filter.ALL),
    ("Завершённые", _Filter.DONE),
    ("Отклонённые", _Filter.DENIED),
    ("Открытые", _Filter.OPENED),
    ("В работе", _Filter.IN_PROGRESS),
    ("Тестирование", _Filter.TESTING),
]


@dataclass(frozen=True)
class _ListState:
    status: _Filter = _Filter.OPENED
    sort_by_likes: bool = False
    only_liked: bool = False

    def encode(self) -> str:
        return f"{self.status.value}:{'l' if self.sort_by_likes else 'p'}:{'l' if self.only_liked else 'a'}"

    @classmethod
    def decode(cls, s: str) -> "_ListState":
        if not s:
            return cls()
        parts = s.split(":")
        try:
            status = _Filter(int(parts[0]))
        except (ValueError, IndexError):
            status = _Filter.OPENED
        sort_by_likes = len(parts) > 1 and parts[1] == "l"
        only_liked = len(parts) > 2 and parts[2] == "l"
        return cls(status=status, sort_by_likes=sort_by_likes, only_liked=only_liked)

    def replace(self, **kw) -> "_ListState":
        return _ListState(
            status=kw.get("status", self.status),
            sort_by_likes=kw.get("sort_by_likes", self.sort_by_likes),
            only_liked=kw.get("only_liked", self.only_liked),
        )


class FeatureRequestFeature(Feature):
    command = "fr"
    aliases = ("featurerequest",)
    description = "Управление фича-реквестами"
    help_examples = [
        "«добавь фичу тёмная тема» → /fr тёмная тема",
        "«покажи фича-реквесты» → /fr list",
        "«отметь фичу 7 выполненной» → /fr done 7",
        "«установи приоритет 1 для фичи 3» → /fr 3 priority 1",
        "«лайкни фичу 5» → /fr like 5",
    ]

    feature_requests = collection("feature_requests")

    @tool
    async def chat_ideas(self, ctx, status: Literal["open", "in_progress", "testing", "done", "denied", "all"] = "all",
                         mine: bool = False):
        """Предложения по улучшению бота из текущего чата, их статус и приоритет. mine — только свои."""
        return [
            {"id": f.id, "text": f.text, "status": f.status.name.lower(), "priority": f.priority,
             "mine": f.author_id == ctx.user_id, "my_vote": ctx.user_id in f.votes}
            for f in self.feature_requests.filter(chat_id=ctx.chat_id)
            if (not mine or f.author_id == ctx.user_id) and (status == "all" or status == f.status.name.lower())
        ]

    @tool(confirm="Добавить предложение «{text}»?")
    async def idea_create(self, ctx, text: str):
        """Добавить предложение по улучшению бота в этом чате."""
        if not text.strip():
            raise ValueError("Укажи текст предложения.")
        fr = self._new_idea(ctx, text.strip(), get_message(ctx.update).message_id, None)
        await self.feature_requests.save()
        return f"Предложение №{fr.id} добавлено · {fr.text}"

    def _vote_preview(self, ctx, id, voted):
        fr = self.feature_requests.find_by(chat_id=ctx.chat_id, id=id)
        if not fr:
            raise ValueError("В этой беседе нет такого предложения.")
        action = "Поддержать" if voted else "Снять голос за"
        return f"{action} №{id} «{fr.text}»?"

    @tool(confirm=_vote_preview)
    async def idea_vote(self, ctx, id: int, voted: bool):
        """Поддержать предложение этой беседы (true) или отозвать свой голос (false)."""
        fr = self.feature_requests.find_by(chat_id=ctx.chat_id, id=id)
        if not fr:
            raise ValueError("Предложение не найдено.")
        if set_vote(fr, ctx.user_id, voted):
            await self.feature_requests.save()
        return f"Предложение №{id} · голосов {len(fr.votes)}"

    @subcommand("", description="Список открытых")
    async def list_default(self, ctx: FeatureContext):
        await self.paginate(ctx, "frs", metadata=_ListState().encode())

    @subcommand("list", description="Список открытых")
    async def list_alias(self, ctx: FeatureContext):
        await self.paginate(ctx, "frs", metadata=_ListState().encode())

    @subcommand("help", description="Справка по командам")
    async def help_cmd(self, ctx: FeatureContext):
        await ctx.reply(self.help() or "Нет описания", markdown=False)

    @subcommand(
        "<fr_id:int> priority <p:int>",
        description="Сменить приоритет",
        permission="feature_request.priority",
        self_enforced=True,
    )
    async def set_priority(self, ctx: FeatureContext, fr_id: int, p: int):
        if p < 1 or p > 5:
            await ctx.reply("Приоритет должен быть от 1 до 5")
            return
        items = list(self.feature_requests)
        if fr_id <= 0 or fr_id > len(items):
            await ctx.reply("Фича-реквеста с таким номером не существует")
            return
        fr = items[fr_id - 1]
        if fr.author_id != ctx.user_id and not ctx.repository.has_permission(
            ctx.user_id, "feature_request.priority"
        ):
            await ctx.reply("Вы не можете изменять приоритет этого фича-реквеста")
            return
        fr.priority = p
        await self.feature_requests.save()
        emoji = _PRIORITY_EMOJI.get(p, "⚪")
        await ctx.reply(f"Приоритет фича-реквеста #{fr_id} изменён на {emoji} {p}")

    @subcommand(
        "<fr_id:int> note <text:rest>",
        description="Добавить примечание",
        permission="feature_request.note",
        self_enforced=True,
    )
    async def add_note(self, ctx: FeatureContext, fr_id: int, text: str):
        text = text.strip()
        if not text:
            await ctx.reply("Укажите текст примечания")
            return
        items = list(self.feature_requests)
        if fr_id <= 0 or fr_id > len(items):
            await ctx.reply("Фича-реквеста с таким номером не существует")
            return
        fr = items[fr_id - 1]
        if fr.author_id != ctx.user_id and not ctx.repository.has_permission(
            ctx.user_id, "feature_request.note"
        ):
            await ctx.reply("Вы не можете добавлять примечания к этому фича-реквесту")
            return
        fr.notes.append(text)
        await self.feature_requests.save()
        await ctx.reply(f"Примечание добавлено к фича-реквесту #{fr_id}")

    @subcommand("<fr_id:int>", description="Просмотр")
    async def view(self, ctx: FeatureContext, fr_id: int):
        items = list(self.feature_requests)
        if fr_id <= 0 or fr_id > len(items):
            await ctx.reply("Фича-реквеста с таким номером не существует")
            return
        await ctx.reply(self._render_view(items[fr_id - 1]))

    @subcommand(
        "done <ids:rest>",
        description="Сменить статус: done",
        permission="feature_request.status",
        self_enforced=True,
    )
    async def cmd_done(self, ctx, ids):
        await self._batch_status(ctx, "done", ids.split())

    @subcommand(
        "deny <ids:rest>",
        description="Сменить статус: deny",
        permission="feature_request.status",
        self_enforced=True,
    )
    async def cmd_deny(self, ctx, ids):
        await self._batch_status(ctx, "deny", ids.split())

    @subcommand(
        "reopen <ids:rest>",
        description="Сменить статус: reopen",
        permission="feature_request.status",
        self_enforced=True,
    )
    async def cmd_reopen(self, ctx, ids):
        await self._batch_status(ctx, "reopen", ids.split())

    @subcommand(
        "inprogress <ids:rest>",
        description="Сменить статус: inprogress",
        permission="feature_request.status",
        self_enforced=True,
    )
    async def cmd_inprogress(self, ctx, ids):
        await self._batch_status(ctx, "inprogress", ids.split())

    @subcommand(
        "testing <ids:rest>",
        description="Сменить статус: testing",
        permission="feature_request.status",
        self_enforced=True,
    )
    async def cmd_testing(self, ctx, ids):
        await self._batch_status(ctx, "testing", ids.split())

    @subcommand("like <ids:rest>", description="Лайкнуть/снять лайк")
    async def cmd_like(self, ctx: FeatureContext, ids: str):
        await self._batch_like(ctx, ids.split())

    def _new_idea(self, ctx, text, message_id, source_id):
        fr = FeatureRequest(
            id=max((item.id for item in self.feature_requests), default=0) + 1,
            author_name=get_from_user(ctx.update).name, text=text, author_id=ctx.user_id,
            message_id=message_id, chat_id=ctx.chat_id, creation_timestamp=datetime.datetime.now().timestamp(),
            source_message_id=source_id,
        )
        self.feature_requests.add(fr)
        return fr

    @subcommand("<text:rest>", description="Добавить фичу", catchall=True)
    async def add(self, ctx: FeatureContext, text: str):
        if ctx.message is None:
            return
        fr = self._new_idea(ctx, text, ctx.message.message_id, ctx.message.message_id)
        fr_id = fr.id
        reply = await ctx.reply(
            f"Фича-реквест #{fr_id} добавлен\n"
            f"_Поставь ❤️ реакцию на это сообщение, чтобы лайкнуть_"
        )
        if reply is not None:
            fr.message_id = reply.message_id
        await self.feature_requests.save()

    _EDIT_WINDOW_SECONDS = 10 * 60

    async def message_edited(self, context):
        message = context.message
        if message is None or not message.text:
            return False
        chat_id = message.chat_id
        msg_id = message.message_id
        fr = self.feature_requests.find_by(
            chat_id=chat_id, source_message_id=msg_id
        )
        if fr is None:
            return False
        new_text = self._extract_fr_text(message.text)
        if new_text is None or new_text == fr.text:
            return False

        from steward.framework import from_chat_context
        feature_ctx = from_chat_context(context)

        created = fr.creation_timestamp or 0
        if created and (datetime.datetime.now().timestamp() - created) > self._EDIT_WINDOW_SECONDS:
            await feature_ctx.reply(
                f"Фича-реквест #{fr.id} создан давно — правка из чата уже не "
                f"применяется (окно 10 минут)."
            )
            return True

        fr.text = new_text
        await self.feature_requests.save()
        await feature_ctx.reply(f"Текст фича-реквеста #{fr.id} обновлён")
        return True

    @staticmethod
    def _extract_fr_text(text: str) -> str | None:
        stripped = text.lstrip()
        for prefix in ("/fr@", "/fr", "/featurerequest@", "/featurerequest"):
            if stripped.lower().startswith(prefix.lower()):
                rest = stripped[len(prefix):]
                if prefix.endswith("@"):
                    space = rest.find(" ")
                    if space == -1:
                        return ""
                    rest = rest[space + 1:]
                return rest.strip()
        return None

    @paginated("frs", per_page=15, header="Фича реквесты", parse_mode="HTML")
    def frs_page(self, ctx: FeatureContext, metadata: str):
        state = _ListState.decode(metadata)
        items = [fr for fr in self.feature_requests.all() if _STATUS_FILTERS[state.status](fr)]
        if state.only_liked:
            items = [fr for fr in items if fr.votes]
        if state.sort_by_likes:
            items.sort(key=lambda fr: (-len(fr.votes), fr.priority))
        else:
            items.sort(key=lambda fr: fr.priority)

        def fmt(fr: FeatureRequest):
            p = _PRIORITY_EMOJI.get(fr.priority, "⚪")
            votes = f" ❤️{len(fr.votes)}" if fr.votes else ""
            return tg.join(p, votes, " ", tg.code(fr.author_name), ": ", _render_mentions(fr.text))

        def render(batch):
            return format_lined_list(items=[(fr.id, fmt(fr)) for fr in batch], delimiter=". ")

        sort_label = "Сорт: ❤️ лайки" if state.sort_by_likes else "Сорт: 🎯 приоритет"
        likes_label = "❤️ Только с лайками" if not state.only_liked else "📋 Все"
        extra = Keyboard.row(
            self.page_button(
                "frs", sort_label,
                metadata=state.replace(sort_by_likes=not state.sort_by_likes).encode(),
                page=0,
            ),
            self.page_button(
                "frs", likes_label,
                metadata=state.replace(only_liked=not state.only_liked).encode(),
                page=0,
            ),
        )
        extra.append_row(*[
            self.page_button("frs", label, metadata=state.replace(status=f).encode(), page=0)
            for label, f in _FILTER_OPTIONS if f != state.status
        ])
        return items, render, extra

    async def _batch_like(self, ctx: FeatureContext, ids: list[str]):
        if not ids:
            await ctx.reply("Укажите номера фичи-реквеста(ов)")
            return
        items = list(self.feature_requests)
        formatted: list[tuple[int | str, str]] = []
        for raw in ids:
            if not raw.isdigit():
                formatted.append((raw, "Неверный номер фичи-реквеста"))
                continue
            fid = int(raw)
            if fid <= 0 or fid > len(items):
                formatted.append((fid, "Фича-реквеста с таким номером не существует"))
                continue
            fr = items[fid - 1]
            voted = ctx.user_id not in (fr.votes or ())
            set_vote(fr, ctx.user_id, voted)
            icon = "❤️" if voted else "💔"
            formatted.append((fr.id, f"{icon} ({len(fr.votes)})"))
        await self.feature_requests.save()
        await ctx.reply(format_lined_list(formatted))

    @on_reaction
    async def on_react(self, ctx: FeatureContext) -> bool:
        mr = ctx.reaction
        if mr is None:
            return False
        chat_id = mr.chat.id if mr.chat else None
        user_id = mr.user.id if mr.user else None
        if chat_id is None or user_id is None:
            return False
        fr = self.feature_requests.find_by(chat_id=chat_id, message_id=mr.message_id)
        if fr is None:
            return False
        has_vote = any(
            isinstance(r, ReactionTypeEmoji)
            and _strip_variation(r.emoji) in _VOTE_EMOJIS
            for r in (mr.new_reaction or [])
        )
        if set_vote(fr, user_id, has_vote):
            await self.feature_requests.save()
        return False

    async def _batch_status(self, ctx: FeatureContext, cmd: str, ids: list[str]):
        if not ids:
            await ctx.reply("Укажите номера фичи-реквеста(ов)")
            return
        error_list, new_status = _STATUS_COMMANDS[cmd]
        results: list[tuple[int | str, str | None, str | None]] = []
        items = list(self.feature_requests)
        for raw in ids:
            if not raw.isdigit():
                results.append((raw, "Неверный номер фичи-реквеста", None))
                continue
            fid = int(raw)
            if fid <= 0 or fid > len(items):
                results.append((fid, "Фича-реквеста с таким номером не существует", None))
                continue
            fr = items[fid - 1]
            err = self._validate(ctx.user_id, fr, error_list)
            if err is not None:
                results.append((fr.id, err, None))
                continue
            set_status(fr, new_status, ctx.user_id, ctx.message.message_id if ctx.message else 0)
            results.append((fr.id, None, fr.text))

        await self.feature_requests.save()
        results.sort(key=lambda x: x[1] is None)
        is_closing = new_status in [FeatureRequestStatus.DONE, FeatureRequestStatus.DENIED]
        formatted = []
        for fid, err, text in results:
            if err is None and text is not None and is_closing:
                formatted.append((fid, tg.join("✅ ", _render_mentions(text))))
            elif err is None:
                formatted.append((fid, "✅"))
            else:
                formatted.append((fid, err))
        await ctx.reply(format_lined_list(formatted))

    def _validate(self, user_id: int, fr: FeatureRequest, messages: list[str | None]):
        statuses = [
            FeatureRequestStatus.DONE,
            FeatureRequestStatus.DENIED,
            FeatureRequestStatus.OPEN,
            FeatureRequestStatus.IN_PROGRESS,
            FeatureRequestStatus.TESTING,
        ]
        for i, status in enumerate(statuses):
            if fr.status == status and messages[i] is not None:
                return messages[i]
        if not can_edit(self.repository, fr, user_id, "feature_request.status"):
            return "Вы не можете редактировать статус этого фича-реквеста"
        return None

    def _render_view(self, fr: FeatureRequest) -> str:
        status_text = STATUS_LABELS.get(fr.status, "Неизвестен")
        p_emoji = _PRIORITY_EMOJI.get(fr.priority, "⚪")
        date_str = ""
        if fr.creation_timestamp:
            dt = datetime.datetime.fromtimestamp(fr.creation_timestamp)
            date_str = f"\nДата: {dt.strftime('%d.%m.%Y %H:%M')}"
        history_text = ""
        if fr.history:
            history_text = "\n\nИстория изменений:"
            for change in fr.history:
                ch_dt = datetime.datetime.fromtimestamp(change.timestamp)
                ch_status = STATUS_LABELS.get(change.status, "Неизвестен")
                history_text += f"\n• {ch_status} ({ch_dt.strftime('%d.%m.%Y %H:%M')})"
        notes_text = ""
        if fr.notes:
            notes_text = "\n\nПримечания:"
            for i, note in enumerate(fr.notes, 1):
                notes_text += f"\n{i}. {note}"
        votes_text = f"\nЛайки: ❤️ {len(fr.votes)}" if fr.votes else ""
        return tg.join(
            f"Фича-реквест #{fr.id}\n"
            f"Статус: {status_text}\n"
            f"Приоритет: {p_emoji} {fr.priority}\n"
            "Автор: ", tg.code(fr.author_name), "\nТекст: ", _render_mentions(fr.text),
            f"{votes_text}{date_str}{history_text}{notes_text}"
        )
