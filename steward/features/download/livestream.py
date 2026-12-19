class LiveStreamError(Exception):
    """Запрет загрузки действует и для резервных загрузчиков."""


def reject_live_stream(info: dict, *, incomplete=False) -> None:
    # yt-dlp вызывает фильтр и для предварительных, и для полных данных видео.
    # Останавливаем загрузку до запуска FFmpeg, даже если размер потока неизвестен.
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise LiveStreamError("Прямые трансляции не скачиваю. Пришли запись после окончания эфира.")
