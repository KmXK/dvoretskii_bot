"""Count active humans once across the bot or within one chat."""


def active_users_query(users, chat_id: int | None, window: str) -> str:
    filters = [] if chat_id is None else [f'chat_id="{chat_id}"']

    def increase(name: str, *extra: str) -> str:
        selector = ",".join([*filters, *extra])
        return f"increase({name}{{{selector}}}{window})"

    filters.append('user_id=~"[1-9][0-9]*"')
    bots = sorted({u.id for u in users if u.is_bot})
    if bots:
        filters.append('user_id!~"' + "|".join(map(str, bots)) + '"')
    sources = [
        increase("bot_messages_total", 'action_type="callback"'),
        increase("bot_downloads_total"),
        increase("bot_handled_group_messages_total"),
    ]
    if chat_id is None or chat_id > 0:
        private = ['chat_id=~"[1-9][0-9]*"'] if chat_id is None else []
        sources.append(increase("bot_messages_total", 'action_type="chat"', *private))
    return "sum(max by (user_id) (" + " or ".join(sources) + ") >bool 0)"
