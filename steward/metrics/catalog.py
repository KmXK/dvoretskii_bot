METRIC_META = {
    "bot_ai_search_calls_total": ("ИИ · веб-поиски", "🤖"),
    "bot_ai_cache_requests_total": ("ИИ · вызовы с чтением или записью кэша", "🤖"),
    "bot_ai_image_input_tokens_total": ("ИИ · токены изображений на входе", "🤖"),
    "bot_ai_audio_output_tokens_total": ("ИИ · токены аудио на выходе", "🤖"),
    "bot_ai_audio_input_tokens_total": ("ИИ · токены аудио на входе", "🤖"),
    "bot_ai_tokens_total": ("ИИ · всего токенов", "🤖"),
    "bot_ai_cost_component_usd_total": ("ИИ · составляющие стоимости в USD", "🤖"),
    "bot_ai_ledger_errors_total": ("ИИ · ошибки записи расходов", "🤖"),
    "bot_ai_unpriced_total": ("ИИ · ответы без цены", "🤖"),
    "bot_ai_cache_hits_total": ("ИИ · попадания в кэш", "🤖"),
    "bot_ai_requests_total": ("ИИ · запросы к моделям", "🤖"),
    "bot_ai_cost_usd_total": ("ИИ · стоимость в USD", "🤖"),
    "bot_ai_reasoning_tokens_total": ("ИИ · токены рассуждения", "🤖"),
    "bot_ai_written_tokens_total": ("ИИ · запись в кэш", "🤖"),
    "bot_ai_cached_tokens_total": ("ИИ · чтение из кэша", "🤖"),
    "bot_ai_output_tokens_total": ("ИИ · выходные токены", "🤖"),
    "bot_ai_input_tokens_total": ("ИИ · входные токены", "🤖"),
    "pets_actions_total": ("Чистые лапки · действия", "🐾"),
    "pets_boxes_total": ("Чистые лапки · коробки", "📦"),
    "pets_album_total": ("Чистые лапки · альбом", "📖"),
    "party_events_total": ("Игры для компании · события комнат", "🎲"),
    "belarus_solo_rounds_total": ("Свободная игра: ответы", "📍"),
    "belarus_solo_games_total": ("Свободная игра: партии", "🗺️"),
    "belarus_duel_rounds_total": ("Дуэли: ответы", "📍"),
    "belarus_duel_games_total": ("Дуэли: завершённые попытки игроков", "🗺️"),
    "belarus_duel_monkeys_total": ("Дуэли: приз победителю", "🐵"),
    "belarus_rounds_total": ("Беларусь дня: ответы", "📍"),
    "belarus_games_total": ("Беларусь дня: завершённые игры", "🗺️"),
    "belarus_monkeys_total": ("Беларусь дня: обезьянки", "🐵"),
    "bot_messages_total": ("Сообщения", "💬"),
    "bot_downloads_total": ("Скачивания", "🎬"),
    "bot_curse_words_total": ("Маты", "🤬"),
    "bot_curse_punishment_done_total": ("Наказания", "👮"),
    "poker_games_total": ("Покер: игры", "🃏"),
    "poker_games_won_total": ("Покер: победы", "🏆"),
    "poker_hands_total": ("Покер: руки", "🃏"),
    "poker_combinations_total": ("Покер: комбинации", "🎴"),
    "poker_combinations_won_total": ("Покер: победные комбо", "🎴"),
    "poker_chips_won_total": ("Покер: фишки выиграно", "🪙"),
    "poker_chips_lost_total": ("Покер: фишки проиграно", "🪙"),
    "casino_games_total": ("Казино: игры", "🎰"),
    "casino_monkeys_bet_total": ("Обезьянки: ставки", "🐵"),
    "casino_monkeys_won_total": ("Обезьянки: выигрыши", "🐵"),
    "casino_bonus_total": ("Казино: бонусы", "🎁"),
    "tennis_points_total": ("Настольный теннис: очки +1", "🏓"),
    "tennis_point_interval_seconds_count": ("Настольный теннис: замеры между очками", "🏓"),
    "tennis_point_interval_seconds_sum": ("Настольный теннис: время между очками, с", "🏓"),
    "bot_handled_group_messages_total": ("Обработанные сообщения групп", "💬"),
    "bot_handler_calls_total": ("Вызовы хендлеров", "⚙️"),
}


DOWNLOAD_SOURCES = {
    "reels": "Instagram", "instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube",
    "music": "Яндекс Музыка", "yandex_music": "Яндекс Музыка", "threads": "Threads",
    "pinterest": "Pinterest", "instagram.com": "Instagram", "music.yandex": "Яндекс Музыка",
    "pinterest.com": "Pinterest", "pin.it": "Pinterest", "threads.net": "Threads",
    "threads.com": "Threads", "youtube.com": "YouTube", "youtu.be": "YouTube",
}


def metric_meta(name: str) -> tuple[str, str, bool]:
    if name in METRIC_META:
        label, emoji = METRIC_META[name]
        return label, emoji, True
    pretty = name.removeprefix("bot_").removesuffix("_total").replace("_", " ").capitalize()
    return pretty, "📊", False
