import datetime
import time
from typing import Literal

from telegram import MessageEntity

from steward.data.models.incident import (
    INCIDENT_STATUS_OPEN,
    INCIDENT_STATUS_RESOLVED,
    Incident,
)
from steward.features.incident.service import can_manage, set_status
from steward.framework import (
    CommandInput,
    Feature,
    FeatureContext,
    collection,
    paginated,
    subcommand,
    tool,
)
from steward.framework import text as tg


def _format_when(ts: float) -> str:
    dt = datetime.datetime.fromtimestamp(ts)
    return dt.strftime("%d.%m %H:%M")


def _is_open(inc: Incident) -> bool:
    return inc.status == INCIDENT_STATUS_OPEN


class IncidentFeature(Feature):
    command = "incident"
    description = "Зафиксировать инцидент в чате"
    help_examples = [
        "/incident упал прод в пятницу вечером",
        "/incident — показать список открытых",
        "/incident all — все инциденты",
        "/incident close 3 — закрыть",
        "/incident reopen 3 — переоткрыть",
        "/incident remove 3 — удалить",
    ]

    incidents = collection("incidents")
    users = collection("users")

    @tool
    async def chat_incidents(self, ctx, status: Literal["open", "resolved", "all"] = "open", mine: bool = False):
        """Инциденты этой беседы. mine оставляет только сообщения автора вопроса."""
        return [
            {"id": i.id, "text": i.text, "status": i.status, "mine": i.author_id == ctx.user_id,
             "created": _format_when(i.created_at), "closed": _format_when(i.closed_at) if i.closed_at else None}
            for i in self.incidents.filter(chat_id=ctx.chat_id)
            if (not mine or i.author_id == ctx.user_id) and (status == "all" or i.status == status)
        ]

    @subcommand("", description="Список открытых инцидентов чата")
    async def list_open(self, ctx: FeatureContext, _content: CommandInput):
        await self.paginate(ctx, "incidents", metadata=f"{ctx.chat_id}:open")

    @subcommand("list", description="Список открытых")
    async def list_alias(self, ctx: FeatureContext, _content: CommandInput):
        await self.paginate(ctx, "incidents", metadata=f"{ctx.chat_id}:open")

    @subcommand("all", description="Все инциденты (включая закрытые)")
    async def list_all(self, ctx: FeatureContext, _content: CommandInput):
        await self.paginate(ctx, "incidents", metadata=f"{ctx.chat_id}:all")

    @subcommand("close <id:int>", description="Закрыть инцидент")
    async def close(self, ctx: FeatureContext, _content: CommandInput, id: int):
        incident = self.incidents.find_by(id=id, chat_id=ctx.chat_id)
        if incident is None:
            await ctx.reply("Инцидент не найден")
            return
        if incident.status != INCIDENT_STATUS_OPEN:
            await ctx.reply("Инцидент уже закрыт")
            return
        if not can_manage(incident, ctx.user_id, self.repository.db.admin_ids):
            await ctx.reply("Закрывать может только автор или админ")
            return
        set_status(incident, INCIDENT_STATUS_RESOLVED, ctx.user_id)
        await self.incidents.save()
        await ctx.reply(f"✅ Инцидент №{id} закрыт")

    @subcommand("reopen <id:int>", description="Переоткрыть закрытый")
    async def reopen(self, ctx: FeatureContext, _content: CommandInput, id: int):
        incident = self.incidents.find_by(id=id, chat_id=ctx.chat_id)
        if incident is None:
            await ctx.reply("Инцидент не найден")
            return
        if incident.status == INCIDENT_STATUS_OPEN:
            await ctx.reply("Инцидент и так открыт")
            return
        if not can_manage(incident, ctx.user_id, self.repository.db.admin_ids):
            await ctx.reply("Переоткрывать может только автор или админ")
            return
        set_status(incident, INCIDENT_STATUS_OPEN, ctx.user_id)
        await self.incidents.save()
        await ctx.reply(f"🔁 Инцидент №{id} переоткрыт")

    @subcommand("remove <id:int>", description="Удалить инцидент")
    async def remove(self, ctx: FeatureContext, _content: CommandInput, id: int):
        incident = self.incidents.find_by(id=id, chat_id=ctx.chat_id)
        if incident is None:
            await ctx.reply("Инцидент не найден")
            return
        if not can_manage(incident, ctx.user_id, self.repository.db.admin_ids):
            await ctx.reply("Удалять может только автор или админ")
            return
        self.incidents.remove(incident)
        await self.incidents.save()
        await ctx.reply(f"Инцидент №{id} удалён")

    @subcommand("<text:rest>", description="Зафиксировать инцидент", catchall=True)
    async def add(self, ctx: FeatureContext, _content: CommandInput, text: str):
        text = text.strip()
        if not text:
            await ctx.reply("Что за инцидент-то? Напиши после /incident описание")
            return
        incident = self.incidents.add(Incident(
            id=0,
            chat_id=ctx.chat_id,
            author_id=ctx.user_id,
            text=text,
            created_at=time.time(),
        ))
        await self.incidents.save()

        mention = self._admin_mention()
        body = f"🚨 Инцидент №{incident.id} зафиксирован\n\n{text}"
        if mention:
            body = f"{body}\n\nЗовём {mention}"
        await ctx.reply(body, markdown=False)

    def _admin_mention(self) -> str:
        """Текстовое упоминание для созыва. Сначала пробуем @KmXKK
        (исторический владелец бота), иначе — первый админ из admin_ids."""
        preferred = next(
            (u for u in self.users if u.username and u.username.lower() == "kmxkk"),
            None,
        )
        if preferred:
            return f"@{preferred.username}"
        for admin_id in self.repository.db.admin_ids:
            user = self.users.find_by(id=admin_id)
            if user and user.username:
                return f"@{user.username}"
        return ""

    @paginated("incidents", per_page=10, header="📋 Инциденты", parse_mode="HTML")
    def incidents_page(self, ctx: FeatureContext, metadata: str):
        chat_str, _, mode = metadata.partition(":")
        chat_id = int(chat_str)
        if chat_id != ctx.chat_id:
            return [], (lambda batch: "Нет доступа к инцидентам другого чата"), None

        mode = mode or "open"
        items = [i for i in self.incidents if i.chat_id == chat_id]
        if mode == "open":
            items = [i for i in items if _is_open(i)]
        items.sort(key=lambda i: i.created_at, reverse=True)

        header = "🚨 Открытые инциденты" if mode == "open" else "📋 Все инциденты"

        def render(batch: list[Incident]) -> str:
            if not batch:
                return (
                    "Открытых инцидентов нет 🎉"
                    if mode == "open"
                    else "Инцидентов пока нет"
                )
            lines = [header]
            for inc in batch:
                author = self.users.find_by(id=inc.author_id)
                name = (
                    author.first_name or author.username if author else None
                ) or f"id{inc.author_id}"
                when = _format_when(inc.created_at)
                marker = "🟥" if _is_open(inc) else "✅"
                lines.append(tg.join(marker, " ", tg.code(str(inc.id)), f". {when} · {name}: {inc.text}"))
            return tg.join(*lines, sep="\n")

        return items, render
