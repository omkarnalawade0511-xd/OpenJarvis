"""Tests for the Instagram DM channel."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock

import httpx
import pytest

from openjarvis.channels._stubs import ChannelStatus
from openjarvis.channels.instagram_channel import (
    InstagramChannel,
    split_text,
    verify_signature,
)
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.registry import ChannelRegistry
from tests.channels.channel_test_helpers import make_common_channel_tests


@pytest.fixture(autouse=True)
def _register_instagram():
    if not ChannelRegistry.contains("instagram"):
        ChannelRegistry.register_value("instagram", InstagramChannel)


TestCommonChannel = make_common_channel_tests(
    InstagramChannel, "instagram", constructor_kwargs={"access_token": "tok"}
)


def _client(status=200, seen=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        return httpx.Response(status, json={"message_id": "m1"})

    return httpx.Client(transport=httpx.MockTransport(handler))


class TestConnect:
    def test_no_token_is_error(self, monkeypatch):
        monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
        ch = InstagramChannel()
        ch.connect()
        assert ch.status() == ChannelStatus.ERROR

    def test_env_token(self, monkeypatch):
        monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "envtok")
        ch = InstagramChannel()
        ch.connect()
        assert ch.status() == ChannelStatus.CONNECTED


class TestSend:
    def test_request_shape(self):
        seen: list[httpx.Request] = []
        ch = InstagramChannel("tok", ig_user_id="123", client=_client(seen=seen))
        assert ch.send("IGSID9", "नमस्ते") is True
        req = seen[0]
        assert str(req.url) == "https://graph.instagram.com/v21.0/123/messages"
        assert req.headers["authorization"] == "Bearer tok"
        body = json.loads(req.content)
        assert body == {"recipient": {"id": "IGSID9"}, "message": {"text": "नमस्ते"}}

    def test_long_text_is_split(self):
        seen: list[httpx.Request] = []
        ch = InstagramChannel("tok", client=_client(seen=seen))
        assert ch.send("u", "word " * 600) is True
        assert len(seen) >= 3
        for r in seen:
            assert len(json.loads(r.content)["message"]["text"].encode()) <= 1000

    def test_api_error_returns_false(self):
        ch = InstagramChannel("tok", client=_client(status=400))
        assert ch.send("u", "hi") is False

    def test_no_token_returns_false(self, monkeypatch):
        monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
        assert InstagramChannel().send("u", "hi") is False

    def test_publishes_event(self):
        bus = EventBus()
        got = []
        bus.subscribe(EventType.CHANNEL_MESSAGE_SENT, got.append)
        ch = InstagramChannel("tok", bus=bus, client=_client())
        ch.send("u", "hi")
        assert len(got) == 1


class TestSplitText:
    def test_short_unchanged(self):
        assert split_text("hello") == ["hello"]

    def test_hindi_never_exceeds_byte_limit(self):
        chunks = split_text("नमस्ते दुनिया " * 200)
        assert len(chunks) > 1
        assert all(len(c.encode()) <= 1000 for c in chunks)
        assert "".join(c.replace(" ", "") for c in chunks) == ("नमस्तेदुनिया" * 200)

    def test_empty(self):
        assert split_text("  ") == []


PAYLOAD = {
    "object": "instagram",
    "entry": [
        {
            "messaging": [
                {"sender": {"id": "A"}, "message": {"mid": "m1", "text": "hello"}},
                {"sender": {"id": "ME"}, "message": {"text": "echo", "is_echo": True}},
                {"sender": {"id": "B"}, "message": {"mid": "m3", "attachments": []}},
            ]
        }
    ],
}


class TestWebhook:
    def test_parse_skips_echo_and_non_text(self):
        msgs = InstagramChannel("tok").parse_webhook(PAYLOAD)
        assert [(m.sender, m.content) for m in msgs] == [("A", "hello")]

    def test_handlers_and_bus(self):
        bus = EventBus()
        got = []
        bus.subscribe(EventType.CHANNEL_MESSAGE_RECEIVED, got.append)
        ch = InstagramChannel("tok", bus=bus)
        h = MagicMock()
        ch.on_message(h)
        ch.handle_webhook(PAYLOAD)
        h.assert_called_once()
        assert len(got) == 1

    def test_bad_handler_does_not_break(self):
        ch = InstagramChannel("tok")
        ch.on_message(MagicMock(side_effect=RuntimeError("boom")))
        assert len(ch.handle_webhook(PAYLOAD)) == 1


class TestSignature:
    def test_valid_and_invalid(self):
        body = b'{"a":1}'
        good = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        assert verify_signature("s3cret", body, good)
        assert not verify_signature("s3cret", body, "sha256=bad")
        assert not verify_signature("", body, good)  # fails closed
        assert not verify_signature("s3cret", body, "")


class TestWebhookRoutes:
    @pytest.fixture
    def client(self):
        pytest.importorskip("fastapi")
        pytest.importorskip("httpx")
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openjarvis.server.webhook_routes import create_webhook_router

        self.bridge = MagicMock()
        self.bridge.handle_incoming.return_value = "reply"
        self.sent = MagicMock()
        ig = MagicMock()
        ig.parse_webhook.side_effect = InstagramChannel("tok").parse_webhook
        ig.send = self.sent
        app = FastAPI()
        app.include_router(
            create_webhook_router(
                self.bridge,
                instagram_verify_token="vt",
                instagram_app_secret="s3cret",
                instagram_channel=ig,
            )
        )
        return TestClient(app)

    def test_verify_ok(self, client):
        r = client.get(
            "/webhooks/instagram",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "vt",
                "hub.challenge": "42",
            },
        )
        assert r.status_code == 200 and r.text == "42"

    def test_verify_wrong_token(self, client):
        r = client.get(
            "/webhooks/instagram",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "nope",
                "hub.challenge": "42",
            },
        )
        assert r.status_code == 403

    def test_post_bad_signature_rejected(self, client):
        r = client.post(
            "/webhooks/instagram",
            content=json.dumps(PAYLOAD),
            headers={"X-Hub-Signature-256": "sha256=bad"},
        )
        assert r.status_code == 403
        self.bridge.handle_incoming.assert_not_called()

    def test_post_valid_routes_and_replies(self, client):
        body = json.dumps(PAYLOAD).encode()
        sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        r = client.post(
            "/webhooks/instagram", content=body, headers={"X-Hub-Signature-256": sig}
        )
        assert r.status_code == 200
        self.bridge.handle_incoming.assert_called_once_with("A", "hello", "instagram")
        self.sent.assert_called_once_with("A", "reply")
