import pytest

from steward.helpers import ai


@pytest.mark.parametrize("proxy", [None, "http://127.0.0.1:8080"])
def test_openrouter_client_accepts_timeout(monkeypatch, proxy):
    monkeypatch.setattr(ai, "openrouter_client", None)
    monkeypatch.setenv("OPENROUTER_KEY", "test")
    if proxy:
        monkeypatch.setenv("DOWNLOAD_PROXY", proxy)
    else:
        monkeypatch.delenv("DOWNLOAD_PROXY", raising=False)

    with ai._ensure_openrouter_client() as client:
        assert client.timeout.connect == 30
        assert client.timeout.read == 120


def test_nvidia_client_accepts_timeout(monkeypatch):
    monkeypatch.setattr(ai, "nvidia_client", None)
    monkeypatch.setenv("NVIDIA_API_KEY", "test")

    with ai._ensure_nvidia_client() as client:
        assert client.timeout.connect == 30
        assert client.timeout.read == 120
