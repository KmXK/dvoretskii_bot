from telegram.error import BadRequest

from steward.features.stats.service import (
    PERIOD_LABELS,
    SCOPE_LABELS,
    STATS,
    STATS_BY_NAME,
    format_line,
    format_monkey_section,
    format_section,
    leaderboard_items,
    monkey_leaderboard,
    Period,
    prev_period,
    promql,
    Scope,
)
from steward.framework import (
    Button,
    Feature,
    FeatureContext,
    Keyboard,
    on_callback,
    subcommand,
    tool,
)
from steward.metrics.base import MetricQueryError

MAIN_TOP_N = 3
DETAIL_TOP_N = 15
WINDOW_SIZE = 2


class StatsFeature(Feature):
    command = "stats"
    description = "Статистика чата"
    help_examples = ["«покажи статистику» → /stats", "«статистика чата» → /stats"]

    @tool()
    async def chat_top(self, ctx: FeatureContext, metric: str, period: str = "day", limit: int = 5):
        """Топ текущего чата по messages, reactions, curses, downloads или monkeys (баланс). Период day, month, alltime. До 15 мест."""
        stat = STATS_BY_NAME.get(metric)
        if not stat or not 1 <= limit <= DETAIL_TOP_N:
            raise ValueError("Укажи известный показатель и от 1 до 15 мест")
        window = Period(period)
        try:
            items = await leaderboard_items(ctx.repository, ctx.metrics, stat, Scope.CHAT, window, ctx.chat_id, limit)
        except MetricQueryError as exc:
            raise ValueError("Источник статистики недоступен") from exc
        return {"metric": metric, "period": "current" if stat.is_db else period, "items": items}

    @subcommand("", description="Открыть статистику")
    async def show(self, ctx: FeatureContext):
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
        if scope == Scope.ALL.value and not ctx.repository.is_admin(ctx.user_id):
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
        if scope == Scope.ALL.value and not ctx.repository.is_admin(ctx.user_id):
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
            ctx.repository.is_admin(ctx.user_id),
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
            ctx.repository.is_admin(ctx.user_id),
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
