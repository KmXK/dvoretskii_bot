from unittest.mock import MagicMock

from steward.features.download.video_summary import enabled
from steward.features.registry import feature_slug, features_in_capability
from steward.features.settings import SettingsFeature
from steward.features.transcribe import (
    AutoVideoTranscriptionFeature,
    TranscribeFeature,
)


def test_manual_and_automatic_transcription_have_separate_settings_items():
    transcription_features = features_in_capability("transcribe")

    assert TranscribeFeature in transcription_features
    assert AutoVideoTranscriptionFeature in transcription_features
    assert SettingsFeature()._feature_button_label(TranscribeFeature) == (
        "Ручная транскрибация (/transcribe)"
    )
    assert SettingsFeature()._feature_button_label(AutoVideoTranscriptionFeature) == (
        "Автотранскрибация видео"
    )


def test_automatic_video_transcription_uses_its_own_setting():
    repository = MagicMock()
    repository.is_capability_enabled.return_value = False
    message = MagicMock(chat_id=-1001)

    assert not enabled(repository, message.chat_id)
    repository.is_capability_enabled.assert_called_once_with(
        -1001,
        AutoVideoTranscriptionFeature,
    )


def test_automatic_video_setting_callback_fits_telegram_limit():
    slug = feature_slug(AutoVideoTranscriptionFeature)
    callback_data = (
        f"settings:feat_toggle|-1009999999999|transcribe|{slug}"
    )

    assert slug == "autovideo"
    assert len(callback_data.encode("utf-8")) <= 64


def test_downloads_start_summaries_without_manual_transcription_and_keep_opt_out():
    from steward.features.settings import service
    from tests.conftest import CHAT_ID, make_repository

    repo = make_repository()
    settings = repo.chat_settings_for(CHAT_ID)
    settings.enabled_capabilities.add("downloads")
    assert enabled(repo, CHAT_ID)
    assert not service.enabled(repo, CHAT_ID, "transcribe")
    assert service.option_info(repo, CHAT_ID, "autovideo")["value"]
    service.change_feature(repo, CHAT_ID, "autovideo", False)
    assert not enabled(repo, CHAT_ID)
    service.change_feature(repo, CHAT_ID, "shazam", True)
    assert not enabled(repo, CHAT_ID)
    service.change_feature(repo, CHAT_ID, "autovideo", True)
    assert enabled(repo, CHAT_ID)
    assert not service.enabled(repo, CHAT_ID, "transcribe")


def test_enabling_another_feature_keeps_automatic_summaries():
    from steward.features.settings import service
    from tests.conftest import CHAT_ID, make_repository

    repo = make_repository()
    service.change_feature(repo, CHAT_ID, "download", True)
    service.change_feature(repo, CHAT_ID, "shazam", True)
    assert enabled(repo, CHAT_ID)
    assert not service.enabled(repo, CHAT_ID, "voicevideo")
