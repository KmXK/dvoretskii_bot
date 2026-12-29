"""Explicit reply ancestry is same-chat, same-topic and tightly bounded."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from telethon.tl.types import PeerChannel

from steward.helpers import reply_ancestors


CHAT_ID = -100123456789


def _bot_message(message_id, *, reply_id, chat_id=CHAT_ID, topic=None, protected=False, guest=None):
    return SimpleNamespace(
        id=message_id,
        chat=SimpleNamespace(id=chat_id, type="supergroup"),
        reply_to_message=(
            SimpleNamespace(id=reply_id, chat=SimpleNamespace(id=chat_id), has_protected_content=False)
            if reply_id is not None else None
        ),
        is_topic_message=topic is not None,
        message_thread_id=topic,
        has_protected_content=protected,
        guest_query_id=guest,
    )


def _stored(message_id, text, *, reply_id=None, chat_id=CHAT_ID, topic=None, peer=None, protected=False):
    reply = None
    if reply_id is not None or topic is not None:
        reply = SimpleNamespace(
            reply_to_msg_id=reply_id,
            reply_to_peer_id=peer,
            forum_topic=topic is not None,
            reply_to_top_id=topic,
        )
    return SimpleNamespace(
        id=message_id,
        chat_id=chat_id,
        raw_text=text,
        rich_message=None,
        reply_to=reply,
        noforwards=protected,
    )


def _client(records):
    client = SimpleNamespace()
    client.get_messages = AsyncMock(side_effect=lambda _chat_id, *, ids: records.get(ids))
    return client


async def test_returns_only_explicit_text_ancestors_oldest_first_without_ids():
    current = _bot_message(40, reply_id=30)
    records = {
        30: _stored(30, "direct text is supplied by Bot API", reply_id=20),
        20: _stored(20, "middle ancestor", reply_id=10),
        10: _stored(10, "oldest ancestor"),
    }
    client = _client(records)

    result = await reply_ancestors.reply_ancestors(client, current)

    assert result == [
        ("user", "Предыдущая реплика в цепочке ответа:\noldest ancestor"),
        ("user", "Предыдущая реплика в цепочке ответа:\nmiddle ancestor"),
    ]
    assert [call.kwargs["ids"] for call in client.get_messages.await_args_list] == [30, 20, 10]
    assert "30" not in result[0][1] and "20" not in result[0][1]


async def test_guest_protected_private_and_missing_client_do_not_fetch():
    client = _client({})
    guest = _bot_message(40, reply_id=30, guest="guest-query")
    assert await reply_ancestors.reply_ancestors(client, guest) == []
    protected = _bot_message(40, reply_id=30, protected=True)
    assert await reply_ancestors.reply_ancestors(client, protected) == []
    private = _bot_message(40, reply_id=30)
    private.chat.type = "private"
    assert await reply_ancestors.reply_ancestors(client, private) == []
    assert await reply_ancestors.reply_ancestors(None, _bot_message(40, reply_id=30)) == []
    client.get_messages.assert_not_awaited()
    unavailable = SimpleNamespace()
    assert await reply_ancestors.reply_ancestors(unavailable, _bot_message(40, reply_id=30)) == []


async def test_cross_chat_and_cross_topic_records_stop_the_chain():
    cross_peer = _stored(30, "direct", reply_id=20, peer=PeerChannel(987654321))
    client = _client({30: cross_peer})
    assert await reply_ancestors.reply_ancestors(client, _bot_message(40, reply_id=30)) == []
    client.get_messages.assert_awaited_once_with(CHAT_ID, ids=30)

    topic = 700
    wrong_topic = _stored(30, "direct", reply_id=20, topic=701)
    client = _client({30: wrong_topic})
    current = _bot_message(40, reply_id=30, topic=topic)
    assert await reply_ancestors.reply_ancestors(client, current) == []
    client.get_messages.assert_awaited_once_with(CHAT_ID, ids=30)


async def test_topic_root_is_not_followed_without_explicit_message_reply():
    topic = 700
    direct = _stored(30, "direct", topic=topic)
    client = _client({30: direct, topic: _stored(topic, "topic root")})

    assert await reply_ancestors.reply_ancestors(client, _bot_message(40, reply_id=30, topic=topic)) == []
    client.get_messages.assert_awaited_once_with(CHAT_ID, ids=30)


async def test_cycle_and_depth_budget_stop_additional_rpcs(monkeypatch):
    monkeypatch.setattr(reply_ancestors, "_MAX_ANCESTORS", 3)
    records = {
        30: _stored(30, "direct", reply_id=20),
        20: _stored(20, "one", reply_id=10),
        10: _stored(10, "two", reply_id=5),
        5: _stored(5, "three", reply_id=20),
    }
    client = _client(records)

    result = await reply_ancestors.reply_ancestors(client, _bot_message(40, reply_id=30))

    assert [item[1].splitlines()[-1] for item in result] == ["three", "two", "one"]
    assert client.get_messages.await_count == 4

    cycle_client = _client({
        30: _stored(30, "direct", reply_id=20),
        20: _stored(20, "cycle ancestor", reply_id=30),
    })
    cycle = await reply_ancestors.reply_ancestors(cycle_client, _bot_message(40, reply_id=30))
    assert [item[1].splitlines()[-1] for item in cycle] == ["cycle ancestor"]
    assert cycle_client.get_messages.await_count == 2


async def test_protected_ancestor_stops_before_reading_its_parent():
    direct = _stored(30, "direct", reply_id=20)
    protected = _stored(20, "protected text", reply_id=10, protected=True)
    client = _client({30: direct, 20: protected, 10: _stored(10, "private ancestor")})

    assert await reply_ancestors.reply_ancestors(client, _bot_message(40, reply_id=30)) == []
    assert [call.kwargs["ids"] for call in client.get_messages.await_args_list] == [30, 20]
