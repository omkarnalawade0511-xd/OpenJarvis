"""InstagramChannel — Instagram direct messages via the Meta Graph API.

Uses the *Instagram API with Instagram Login* messaging endpoints
(``POST https://graph.instagram.com/<version>/<ig-user-id>/messages``).

Meta platform rules that shape this adapter (they are not OpenJarvis limits):

* Only **Instagram Business / Creator** accounts are supported.
* You can only message a user who messaged you first, and only within
  24 hours of their last message (standard messaging window).
* A text message is limited to 1000 bytes, so long replies are split.
* Incoming messages arrive through a webhook (``/webhooks/instagram``) that
  must be registered in the Meta developer dashboard.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from typing import Any, Dict, List, Optional

import httpx

from openjarvis.channels._stubs import (
    BaseChannel,
    ChannelHandler,
    ChannelMessage,
    ChannelStatus,
)
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.registry import ChannelRegistry

logger = logging.getLogger(__name__)

_GRAPH_BASE = "https://graph.instagram.com"
_DEFAULT_VERSION = "v21.0"
_MAX_TEXT_BYTES = 1000


def split_text(text: str, limit: int = _MAX_TEXT_BYTES) -> List[str]:
    """Split *text* into chunks of at most *limit* UTF-8 bytes.

    Prefers breaking on newlines, then spaces; never splits a character.
    """
    chunks: List[str] = []
    rest = text.strip()
    while rest:
        if len(rest.encode("utf-8")) <= limit:
            chunks.append(rest)
            break
        # Largest character prefix that fits in `limit` bytes.
        end = len(rest)
        while len(rest[:end].encode("utf-8")) > limit:
            end -= 1
        cut = max(rest.rfind("\n", 0, end), rest.rfind(" ", 0, end))
        if cut <= 0:
            cut = end
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return [c for c in chunks if c]


def verify_signature(app_secret: str, body: bytes, header: str) -> bool:
    """Check Meta's ``X-Hub-Signature-256`` header. Fails closed without a secret."""
    if not app_secret or not header:
        return False
    expected = (
        "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    )
    return hmac.compare_digest(header, expected)


@ChannelRegistry.register("instagram")
class InstagramChannel(BaseChannel):
    """Instagram DM channel adapter.

    Parameters
    ----------
    access_token:
        Instagram user access token with ``instagram_business_manage_messages``.
        Falls back to the ``INSTAGRAM_ACCESS_TOKEN`` env var.
    ig_user_id:
        Your Instagram professional account ID. Falls back to
        ``INSTAGRAM_USER_ID``; if empty, ``me`` is used.
    api_version:
        Graph API version (default ``v21.0``; env ``INSTAGRAM_API_VERSION``).
    bus:
        Optional event bus for publishing channel events.
    client:
        Optional ``httpx.Client`` (used by tests).
    """

    channel_id = "instagram"

    def __init__(
        self,
        access_token: str = "",
        *,
        ig_user_id: str = "",
        api_version: str = "",
        bus: Optional[EventBus] = None,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._access_token = access_token or os.environ.get(
            "INSTAGRAM_ACCESS_TOKEN", ""
        )
        self._ig_user_id = ig_user_id or os.environ.get("INSTAGRAM_USER_ID", "") or "me"
        self._version = (
            api_version
            or os.environ.get("INSTAGRAM_API_VERSION", "")
            or _DEFAULT_VERSION
        )
        self._bus = bus
        self._client = client
        self._handlers: List[ChannelHandler] = []
        self._status = ChannelStatus.DISCONNECTED

    # -- connection lifecycle -------------------------------------------------

    def connect(self) -> None:
        """Mark as connected when an access token is configured."""
        if not self._access_token:
            logger.warning("No Instagram access_token configured")
            self._status = ChannelStatus.ERROR
            return
        self._status = ChannelStatus.CONNECTED

    def disconnect(self) -> None:
        self._status = ChannelStatus.DISCONNECTED

    # -- send -----------------------------------------------------------------

    def send(
        self,
        channel: str,
        content: str,
        *,
        conversation_id: str = "",
        metadata: Dict[str, Any] | None = None,
    ) -> bool:
        """Send a DM.

        Parameters
        ----------
        channel:
            Instagram-scoped user ID (IGSID) of a user who messaged you in
            the last 24 hours.
        content:
            Text to send; split automatically into <=1000-byte messages.
        """
        if not self._access_token:
            logger.warning("Cannot send: no Instagram credentials configured")
            return False
        chunks = split_text(content)
        if not chunks or not channel:
            return False

        url = f"{_GRAPH_BASE}/{self._version}/{self._ig_user_id}/messages"
        headers = {"Authorization": f"Bearer {self._access_token}"}
        client = self._client or httpx.Client(timeout=30.0)
        try:
            for chunk in chunks:
                resp = client.post(
                    url,
                    headers=headers,
                    json={"recipient": {"id": channel}, "message": {"text": chunk}},
                )
                if resp.status_code >= 400:
                    logger.warning(
                        "Instagram send failed (%s): %s",
                        resp.status_code,
                        resp.text[:200],
                    )
                    return False
        except httpx.HTTPError:
            logger.debug("Instagram send failed", exc_info=True)
            return False
        finally:
            if self._client is None:
                client.close()

        self._publish_sent(channel, content, conversation_id)
        return True

    # -- receive --------------------------------------------------------------

    def parse_webhook(self, payload: Dict[str, Any]) -> List[ChannelMessage]:
        """Convert a Meta webhook payload into text ``ChannelMessage`` objects.

        Echoes of our own messages, reactions and non-text messages are skipped.
        """
        out: List[ChannelMessage] = []
        for entry in payload.get("entry", []):
            for ev in entry.get("messaging", []):
                msg = ev.get("message") or {}
                text = msg.get("text")
                if not text or msg.get("is_echo"):
                    continue
                sender = (ev.get("sender") or {}).get("id", "")
                if not sender:
                    continue
                out.append(
                    ChannelMessage(
                        channel="instagram",
                        sender=sender,
                        content=text,
                        message_id=msg.get("mid", ""),
                        conversation_id=sender,
                    )
                )
        return out

    def handle_webhook(self, payload: Dict[str, Any]) -> List[ChannelMessage]:
        """Parse *payload*, publish events and invoke registered handlers."""
        messages = self.parse_webhook(payload)
        for m in messages:
            if self._bus is not None:
                self._bus.publish(
                    EventType.CHANNEL_MESSAGE_RECEIVED,
                    {
                        "channel": "instagram",
                        "sender": m.sender,
                        "content": m.content,
                        "message_id": m.message_id,
                    },
                )
            for h in self._handlers:
                try:
                    h(m)
                except Exception:
                    logger.exception("Instagram message handler failed")
        return messages

    # -- misc -----------------------------------------------------------------

    def status(self) -> ChannelStatus:
        return self._status

    def list_channels(self) -> List[str]:
        return ["instagram"]

    def on_message(self, handler: ChannelHandler) -> None:
        self._handlers.append(handler)

    def _publish_sent(self, channel: str, content: str, conversation_id: str) -> None:
        if self._bus is not None:
            self._bus.publish(
                EventType.CHANNEL_MESSAGE_SENT,
                {
                    "channel": channel,
                    "content": content,
                    "conversation_id": conversation_id,
                },
            )


__all__ = ["InstagramChannel", "split_text", "verify_signature"]
