import html as html_module

from steward.dynamic_rewards import (
    get_dynamic_reward_holder,
    get_holder_display_name,
)
from steward.framework import (
    CommandInput,
    Feature,
    FeatureContext,
    Keyboard,
    collection,
    initiator_only,
    on_callback,
    paginated,
    subcommand,
    tool,
)
from steward.helpers.emoji import (
    format_lined_list_html,
    format_reward_emoji,
    format_reward_html,
)


class MeFeature(Feature):
    command = "me"
    description = "Профиль пользователя"
    help_examples = [
        "«покажи мой профиль» → /me",
        "«мой профиль» → /me",
    ]

    rewards = collection("rewards")
    users = collection("users")

    @tool
    async def my_profile(self, ctx):
        """Текущий баланс обезьянок и награды только автора запроса."""
        user = self.users.find_by(id=ctx.user_id)
        if not user:
            return None
        return {"monkeys": user.monkeys, "rewards": [r.name for r in self.rewards if r.id in user.reward_ids]}

    @subcommand("", description="Показать профиль")
    async def show(self, ctx: FeatureContext, _content: CommandInput):
        text, kb = self._build_profile(ctx.user_id)
        await ctx.reply(text, html=True, markdown=False, keyboard=kb)

    @on_callback(
        "me:rewards",
        schema="<user_id:int>",
        access=initiator_only(field="user_id"),
    )
    async def open_rewards(self, ctx: FeatureContext, user_id: int):
        await self.paginate(ctx, "rewards", metadata=str(user_id))

    @on_callback(
        "me:back",
        schema="<user_id:int>",
        access=initiator_only(field="user_id"),
    )
    async def go_back(self, ctx: FeatureContext, user_id: int):
        text, kb = self._build_profile(user_id)
        await ctx.edit(text, keyboard=kb, html=True, markdown=False)

    @paginated("rewards", per_page=10, header="Ваши достижения", parse_mode="HTML")
    def rewards_page(self, ctx: FeatureContext, metadata: str):
        user_id = int(metadata)
        if user_id != ctx.user_id:
            return [], (lambda batch: "Нет доступа к чужому профилю"), None

        user = self.users.find_by(id=user_id)
        rewards_map = {r.id: r for r in self.rewards}
        items = [
            rewards_map[rid]
            for rid in (user.reward_ids if user else [])
            if rid in rewards_map
        ]

        def render(batch):
            entries: list[tuple[int, str]] = []
            for r in batch:
                text = format_reward_html(r)
                if r.dynamic_key:
                    holder_id = get_dynamic_reward_holder(self.repository, r)
                    if holder_id is not None:
                        name = get_holder_display_name(self.repository, holder_id)
                        text += f" → <code>{html_module.escape(name)}</code>"
                    else:
                        text += " → <i>нет владельца</i>"
                entries.append((r.id, text))
            return format_lined_list_html(items=entries, delimiter=". ")

        extra = Keyboard.row(self.cb("me:back").button("← Назад", user_id=user_id))
        return items, render, extra

    def _build_profile(self, user_id: int) -> tuple[str, Keyboard]:
        user = self.users.find_by(id=user_id)
        rewards_map = {r.id: r for r in self.rewards}
        user_rewards = [
            rewards_map[rid]
            for rid in (user.reward_ids if user else [])
            if rid in rewards_map
        ]
        emojis = (
            " ".join(format_reward_emoji(r) for r in user_rewards) if user_rewards else "нет"
        )
        monkeys = user.monkeys if user else 0
        stand = "нет"
        if user and user.stand_name and user.stand_description:
            stand_name = html_module.escape(user.stand_name)
            stand_description = html_module.escape(user.stand_description)
            stand = f"{stand_name}: {stand_description}"
        text = f"Профиль\n\n🐵 Обезьянки: {monkeys}\nПользователь: {stand}\nДостижения: {emojis}"
        home = self.repository.db.pet_homes.get(str(user_id))
        if home and home.pets:
            pet = home.pets[home.favorite]
            text += f"\nЛюбимец: {'🐰🐶🐱'[pet.kind]} {html_module.escape(pet.name)}"
        kb = Keyboard.row(self.cb("me:rewards").button("Достижения", user_id=user_id))
        return text, kb
