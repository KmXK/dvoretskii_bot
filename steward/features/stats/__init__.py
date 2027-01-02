import asyncio
from typing import Literal

from telegram.error import BadRequest

from steward.features.stats.activity import Metric, Source, activity as read_activity
from steward.features.stats.chart import Chart, activity_chart
from steward.features.stats.service import (
    PERIOD_LABELS,
    SCOPE_LABELS,
    STATS,
    format_line,
    format_monkey_section,
    format_section,
    monkey_leaderboard,
    Period,
    prev_period,
    promql,
    Scope,
)
from steward.features.stats.suggest import suggest_chart
from steward.features.stats.timeline import timeline_report
from steward.framework import (
    CommandInput,
    Button,
    Feature,
    FeatureContext,
    Keyboard,
    on_callback,
    subcommand,
    tool,
)
from steward.framework.access import can_analyze
from steward.metrics.base import MetricQueryError

MAIN_TOP_N = 3
DETAIL_TOP_N = 15
WINDOW_SIZE = 2


class StatsFeature(Feature):
    command = "stats"
    description = "Статистика чата"
    help_examples = ["«покажи статистику» → /stats", "«статистика чата» → /stats"]

    @tool(status="Считаю статистику…")
    async def activity(
        self, ctx: FeatureContext, scope: Literal["me", "chat", "bot"] = "me",
        period: str = "day", by_member: bool = False, metric: Metric = "summary", source: Source = "all",
        group_by: Literal["none", "day", "hour", "source", "action", "result", "game", "event", "combination", "handler"] = "none",
        chart: Chart = "none",
    ):
        """Статистика. me — только автор по всем чатам, chat — эта группа, bot — анонимные итоги.
        summary — сообщения, реакции, мат, скачивания, для chat/bot также активные и известные люди.
        Сколько скинули TikTok за неделю — metric=downloads, source=tiktok, period=7d.
        Считай успешные скачивания, включая inline. Instagram = reels. messages — обычные сообщения,
        bot_messages_total — все действия. Игры без чата, теннис без игрока, handler только для bot.
        party_events_total — события комнат только для bot. Группировка game или event.
        period: day, yesterday, week (7d), this_week (с понедельника), month, year, last_week, last_month,
        alltime, Nd (последние 1–540 суток), previous_Nd (столько же суток перед ними)
        или YYYY-MM-DD..YYYY-MM-DD включительно, Минск. by_member — только текущая группа.
        Интервалы в Минске: yesterday 00:00..06:00, YYYY-MM-DD HH:MM..YYYY-MM-DD HH:MM, 6h.
        Для графика сообщений за ночь в этой группе scope=chat, metric=messages, group_by=hour, chart=auto.
        group_by для одной метрики, hour до 72 часов, day до 90 суток. Для сравнения платформ group_by=source. null — нет наблюдений.
        chart=auto сразу отправляет график по этим данным и завершает ответ. Для динамики
        выбери hour для часов или day для дней, для рейтинга — by_member и одну метрику, для сводки — summary.
        Для календаря активности выбери calendar и одну метрику по дням. Если тема на твой выбор, вызови discover_chart.
        """
        if chart == "calendar":
            if by_member or group_by not in ("day", "none") or (metric == "summary" and source == "all"):
                raise ValueError("Для календаря выбери один показатель по дням")
            group_by = "day"
        if chart != "none" and not by_member and group_by == "none":
            if chart in ("donut", "ranking") and metric in ("downloads", "bot_downloads_total") and source == "all":
                group_by = "source"
            elif chart in ("donut", "ranking"):
                raise ValueError("Для долей или рейтинга нужна разбивка по категориям или участникам")
            elif chart in ("auto", "bar", "line", "area", "table") and (metric != "summary" or source != "all"):
                group_by = "day"
        try:
            data = await read_activity(ctx, scope, period, by_member, metric, source, group_by, chart=chart != "none")
            if chart == "none":
                return data
            if chart == "calendar":
                if "hours" in data:
                    raise ValueError("Для календаря выбери несколько дней")
                if any(v is not None for v in data["days"].values()):
                    return await asyncio.to_thread(timeline_report, data, style="calendar")
                chart = "auto"
            return await asyncio.to_thread(activity_chart, data, group_by, chart)
        except MetricQueryError as exc:
            raise ValueError("Источник статистики недоступен") from exc

    @tool(status="Изучаю статистику и выбираю график…")
    async def discover_chart(
        self, ctx: FeatureContext, scope: Literal["me", "chat", "bot"] = None, period: str = "14d",
    ):
        """Самостоятельно подобрать и отправить интересный график, когда показатель не задан.
        Проверяет доступные ряды и разбивки, сравнивает их, выбирает композицию и рисует PNG.
        По умолчанию в группе исследует эту группу, в личке — автора. bot только по явной просьбе.
        Период как в activity, для динамики до 90 дней. Завершает ответ."""
        return await suggest_chart(ctx, scope or ("chat" if ctx.chat_id < 0 else "me"), period, self.available_to)

    @subcommand("", description="Открыть статистику")
    async def show(self, ctx: FeatureContext, _content: CommandInput):
        text, kb = await self._build_main(
            ctx, Scope.CHAT, Period.DAY, 0, ctx.chat_id
        )
        await ctx.reply(text, keyboard=kb)

    @on_callback(
        "stats:main",
        schema="<scope:literal[chat|all]>|<period:literal[day|month|alltime]>|<offset:int>|<chat_id:int>",
    )
    async def on_main(
        self,
        ctx: FeatureContext,
        scope: str,
        period: str,
        offset: int,
        chat_id: int,
    ):
        if scope == Scope.ALL.value and not can_analyze(ctx):
            scope = Scope.CHAT.value
        if scope == Scope.CHAT.value:
            chat_id = ctx.chat_id
        text, kb = await self._build_main(
            ctx, Scope(scope), Period(period), offset, chat_id
        )
        try:
            await ctx.edit(text, keyboard=kb)
        except BadRequest:
            pass

    @on_callback(
        "stats:detail",
        schema="<scope:literal[chat|all]>|<period:literal[day|month|alltime]>|<idx:int>|<chat_id:int>",
    )
    async def on_detail(
        self,
        ctx: FeatureContext,
        scope: str,
        period: str,
        idx: int,
        chat_id: int,
    ):
        if scope == Scope.ALL.value and not can_analyze(ctx):
            scope = Scope.CHAT.value
        if scope == Scope.CHAT.value:
            chat_id = ctx.chat_id
        text, kb = await self._build_detail(
            ctx, Scope(scope), Period(period), idx, chat_id
        )
        try:
            await ctx.edit(text, keyboard=kb)
        except BadRequest:
            pass

    def _switch_rows(
        self,
        scope: Scope,
        period: Period,
        view: str,
        view_offset: int,
        chat_id: int,
        include_all: bool,
    ) -> list[list[Button]]:
        cb_main = self.cb("stats:main")
        cb_detail = self.cb("stats:detail")

        def cb(s: Scope, p: Period) -> str:
            if view == "main":
                return cb_main(scope=s.value, period=p.value, offset=view_offset, chat_id=chat_id)
            return cb_detail(scope=s.value, period=p.value, idx=view_offset, chat_id=chat_id)

        scopes = list(Scope) if include_all else [Scope.CHAT]
        return [
            [
                Button(
                    text=f"· {SCOPE_LABELS[s]} ·" if s == scope else SCOPE_LABELS[s],
                    callback_data=cb(s, period),
                )
                for s in scopes
            ],
            [
                Button(
                    text=f"· {PERIOD_LABELS[p]} ·" if p == period else PERIOD_LABELS[p],
                    callback_data=cb(scope, p),
                )
                for p in Period
            ],
        ]

    async def _build_main(
        self,
        ctx: FeatureContext,
        scope: Scope,
        period: Period,
        offset: int,
        chat_id: int,
    ) -> tuple[str, Keyboard]:
        n = len(STATS)
        indices = [(offset + i) % n for i in range(min(WINDOW_SIZE, n))]
        sections = []
        for i in indices:
            s = STATS[i]
            if s.is_db:
                entries = monkey_leaderboard(ctx.repository, scope, chat_id, MAIN_TOP_N)
                sections.append(format_monkey_section(entries, s.label))
            else:
                result = await ctx.metrics.query(
                    promql(s, scope, period, chat_id, top_n=MAIN_TOP_N)
                )
                sections.append(format_section(result, s.label))
        header = f"📊 {SCOPE_LABELS[scope]} | {PERIOD_LABELS[period]}"
        text = header + "\n\n" + "\n\n".join(sections)
        rows = self._switch_rows(
            scope,
            period,
            "main",
            offset,
            chat_id,
            can_analyze(ctx),
        )
        cb_detail = self.cb("stats:detail")
        rows.append([
            Button(
                STATS[i].label,
                callback_data=cb_detail(
                    scope=scope.value, period=period.value, idx=i, chat_id=chat_id
                ),
            )
            for i in indices
        ])
        if n > WINDOW_SIZE:
            cb_main = self.cb("stats:main")
            rows.append([
                Button(
                    "‹",
                    callback_data=cb_main(
                        scope=scope.value, period=period.value,
                        offset=(offset - 1) % n, chat_id=chat_id,
                    ),
                ),
                Button(
                    "›",
                    callback_data=cb_main(
                        scope=scope.value, period=period.value,
                        offset=(offset + 1) % n, chat_id=chat_id,
                    ),
                ),
            ])
        return text, Keyboard.grid(rows)

    async def _build_detail(
        self,
        ctx: FeatureContext,
        scope: Scope,
        period: Period,
        idx: int,
        chat_id: int,
    ) -> tuple[str, Keyboard]:
        if idx < 0 or idx >= len(STATS):
            return "Метрика не найдена", Keyboard([])
        m = STATS[idx]
        if m.is_db:
            entries = monkey_leaderboard(ctx.repository, scope, chat_id, DETAIL_TOP_N)
            header = f"{m.label}\n{SCOPE_LABELS[scope]}"
            if not entries:
                text = f"{header}\n\nНет данных"
            else:
                lines = [header, ""]
                for i, (name, val) in enumerate(entries, 1):
                    lines.append(f"{i}. `@{name}` — {val} 🐵")
                text = "\n".join(lines)
        else:
            current = await ctx.metrics.query(
                promql(m, scope, period, chat_id, top_n=DETAIL_TOP_N)
            )
            prev_map: dict[str, float] | None = None
            prev = prev_period(period)
            if prev:
                prev_range, prev_offset = prev
                prev_results = await ctx.metrics.query(
                    promql(m, scope, period, chat_id, range_str=prev_range, offset=prev_offset)
                )
                prev_map = {s.labels.get("user_id", ""): s.value for s in prev_results}
            header = f"{m.label}\n{SCOPE_LABELS[scope]} | {PERIOD_LABELS[period]}"
            if not current:
                text = f"{header}\n\nНет данных"
            else:
                lines = [header, ""]
                for i, item in enumerate(current, 1):
                    lines.append(format_line(i, item, prev_map))
                text = "\n".join(lines)
        rows = self._switch_rows(
            scope,
            period,
            "detail",
            idx,
            chat_id,
            can_analyze(ctx),
        )
        cb_main = self.cb("stats:main")
        rows.append([
            Button(
                "← Назад",
                callback_data=cb_main(
                    scope=scope.value, period=period.value, offset=idx, chat_id=chat_id
                ),
            )
        ])
        return text, Keyboard.grid(rows)
