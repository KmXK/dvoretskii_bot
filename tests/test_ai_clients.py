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


@pytest.mark.parametrize("limit_source", ["openrouter_in_flight_budget", "openrouter_credits"])
async def test_grok_stream_handles_credit_limits(monkeypatch, limit_source):
    import json
    from unittest.mock import AsyncMock

    import httpx
    from openai import APIStatusError, OpenAI

    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(402, headers={"Retry-After": "3"}, json={"error": {
                "message": "credit limit", "metadata": {"limit_source": limit_source},
            }})
        event = {"choices": [{"index": 0, "delta": {"content": "Привет"}}]}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text="data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n")

    sleep = AsyncMock()
    monkeypatch.setattr(ai.asyncio, "sleep", sleep)
    monkeypatch.setattr(ai, "_check_openrouter_limits", lambda _: None)
    with OpenAI(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
        monkeypatch.setattr(ai, "openrouter_client", client)
        result = ai.make_openrouter_stream(1, ai.OpenRouterModel.GROK_4_FAST, [("user", "привет")], max_tokens=1024)
        if limit_source == "openrouter_credits":
            with pytest.raises(APIStatusError):
                await result
            sleep.assert_not_awaited()
            assert len(requests) == 1
        else:
            assert [chunk async for chunk in await result] == ["Привет"]
            sleep.assert_awaited_once_with(3)
            assert len(requests) == 2 and requests[0] == requests[1]
        assert requests[0]["model"] == ai.OpenRouterModel.GROK_4_FAST
        assert requests[0]["max_tokens"] == 1024
