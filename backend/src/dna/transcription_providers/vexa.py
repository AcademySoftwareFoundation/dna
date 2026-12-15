"""Vexa Transcription Provider.

Implementation of the transcription provider using Vexa API.
"""

import asyncio
import json
import logging
import os
from datetime import datetime
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from dna.models.transcription import (
    BotSession,
    BotStatus,
    BotStatusEnum,
    Platform,
    Transcript,
    TranscriptSegment,
)
from dna.transcription_providers.transcription_provider_base import (
    EventCallback,
    ProviderWebSocket,
    TranscriptionProviderBase,
)

logger = logging.getLogger(__name__)

VEXA_STATUS_MAP: dict[str, str] = {
    "requested": "joining",
    "joining": "joining",
    "awaiting_admission": "waiting_room",
    "active": "in_call",
    "in_call": "in_call",
    "transcribing": "transcribing",
    "recording": "transcribing",
    "failed": "failed",
    "stopped": "stopped",
    "completed": "completed",
    "ended": "completed",
}


def _zoom_join_url(
    meeting_id: str, meeting_url: Optional[str], passcode: Optional[str]
) -> str:
    """Build the link Vexa's Zoom bot joins with.

    Vexa refuses Zoom without a meeting_url, so the link is sent alongside the
    numeric native_meeting_id, and a bare meeting ID becomes
    ``https://zoom.us/j/<id>``. Vexa's web bot ignores the separate passcode
    field: it stalls in "joining" unless the passcode is the link's ``pwd``.
    Zoom accepts the plain passcode there as well as the encoded one from
    invite links. Links that already carry a ``pwd`` are returned untouched.
    """
    url = meeting_url or f"https://zoom.us/j/{meeting_id}"
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if not passcode or any(key == "pwd" and value for key, value in query):
        return url
    query = [(key, value) for key, value in query if key != "pwd"]
    query.append(("pwd", passcode))
    return urlunsplit(parts._replace(query=urlencode(query)))


class VexaTranscriptionProvider(TranscriptionProviderBase):
    """Transcription provider implementation using Vexa API."""

    def __init__(self):
        self.base_url = os.getenv("VEXA_API_URL", "https://api.cloud.vexa.ai")
        self.api_key = os.getenv("VEXA_API_KEY", "")
        self._client: Optional[httpx.AsyncClient] = None
        self._ws: Optional[ProviderWebSocket] = None
        self._ws_task: Optional[asyncio.Task[None]] = None
        self._subscribed_meetings: dict[str, EventCallback] = {}
        self._meeting_id_to_key: dict[int, str] = {}
        self._pending_subscriptions: list[str] = []
        self._ws_lock = asyncio.Lock()

    @property
    def ws_url(self) -> str:
        http_url = self.base_url.rstrip("/")
        if http_url.startswith("https://"):
            return http_url.replace("https://", "wss://") + "/ws"
        elif http_url.startswith("http://"):
            return http_url.replace("http://", "ws://") + "/ws"
        return f"wss://{http_url}/ws"

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={
                    "X-API-Key": self.api_key,
                    "Content-Type": "application/json",
                },
                timeout=30.0,
            )
        return self._client

    async def dispatch_bot(
        self,
        platform: Platform,
        meeting_id: str,
        playlist_id: str,
        passcode: Optional[str] = None,
        bot_name: Optional[str] = None,
        language: Optional[str] = None,
        meeting_url: Optional[str] = None,
    ) -> BotSession:
        """Dispatch a bot to join a meeting and start transcription."""
        payload = {
            "platform": platform.value,
            "native_meeting_id": meeting_id,
        }

        if platform == Platform.ZOOM:
            meeting_url = _zoom_join_url(meeting_id, meeting_url, passcode)
        if meeting_url:
            payload["meeting_url"] = meeting_url
        if passcode:
            payload["passcode"] = passcode
        if bot_name:
            payload["bot_name"] = bot_name
        if language:
            payload["language"] = language

        response = await self.client.post("/bots", json=payload)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            # httpx's message omits the body, which is where Vexa says why.
            detail = e.response.text
            logger.error(
                "Vexa rejected bot dispatch for %s:%s (%s): %s",
                platform.value,
                meeting_id,
                e.response.status_code,
                detail,
            )
            raise ValueError(
                f"Vexa rejected the bot ({e.response.status_code}): {detail}"
            ) from e

        data = response.json()
        vexa_meeting_id = data.get("meeting_id") or data.get("id")

        return BotSession(
            platform=platform,
            meeting_id=meeting_id,
            playlist_id=playlist_id,
            status=BotStatusEnum.JOINING,
            vexa_meeting_id=vexa_meeting_id,
            bot_name=bot_name,
            language=language,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )

    async def stop_bot(self, platform: Platform, meeting_id: str) -> bool:
        """Stop a bot that is currently in a meeting."""
        response = await self.client.delete(f"/bots/{platform.value}/{meeting_id}")
        return response.is_success

    async def get_bot_status(self, platform: Platform, meeting_id: str) -> BotStatus:
        """Get the current status of a bot by querying meetings endpoint."""
        try:
            response = await self.client.get("/meetings")
            response.raise_for_status()
            data = response.json()
            meetings = data.get("meetings", [])

            status_map = {
                "requested": BotStatusEnum.JOINING,
                "joining": BotStatusEnum.JOINING,
                "awaiting_admission": BotStatusEnum.WAITING_ROOM,
                "active": BotStatusEnum.IN_CALL,
                "in_call": BotStatusEnum.IN_CALL,
                "transcribing": BotStatusEnum.TRANSCRIBING,
                "recording": BotStatusEnum.TRANSCRIBING,
                "failed": BotStatusEnum.FAILED,
                "stopped": BotStatusEnum.STOPPED,
                "completed": BotStatusEnum.COMPLETED,
                "ended": BotStatusEnum.COMPLETED,
            }

            for meeting in meetings:
                meeting_platform = meeting.get("platform", "")
                native_meeting_id = meeting.get("native_meeting_id", "")
                if (
                    meeting_platform == platform.value
                    and native_meeting_id == meeting_id
                ):
                    meeting_status = meeting.get("status", "").lower()
                    return BotStatus(
                        platform=platform,
                        meeting_id=meeting_id,
                        status=status_map.get(meeting_status, BotStatusEnum.IDLE),
                        message=meeting_status,
                        updated_at=datetime.utcnow(),
                    )

            return BotStatus(
                platform=platform,
                meeting_id=meeting_id,
                status=BotStatusEnum.IDLE,
                message="Meeting not found",
                updated_at=datetime.utcnow(),
            )
        except httpx.HTTPStatusError as e:
            logger.error("Failed to get bot status: %s", e)
            return BotStatus(
                platform=platform,
                meeting_id=meeting_id,
                status=BotStatusEnum.IDLE,
                message="Failed to get status",
                updated_at=datetime.utcnow(),
            )
        except Exception as e:
            logger.exception("Error getting bot status: %s", e)
            return BotStatus(
                platform=platform,
                meeting_id=meeting_id,
                status=BotStatusEnum.IDLE,
                message=str(e),
                updated_at=datetime.utcnow(),
            )

    async def get_transcript(self, platform: Platform, meeting_id: str) -> Transcript:
        """Get the full transcript for a meeting."""
        response = await self.client.get(f"/transcripts/{platform.value}/{meeting_id}")
        response.raise_for_status()
        data = response.json()

        segments = [
            TranscriptSegment(
                text=seg.get("text", ""),
                speaker=seg.get("speaker"),
                start_time=seg.get("start_time"),
                end_time=seg.get("end_time"),
            )
            for seg in data.get("segments", [])
        ]

        return Transcript(
            platform=platform,
            meeting_id=meeting_id,
            segments=segments,
            language=data.get("language"),
            duration=data.get("duration"),
        )

    async def get_active_bots(self) -> list[dict[str, Any]]:
        """Get list of active bots for the current user."""
        try:
            response = await self.client.get("/bots/status")
            response.raise_for_status()
            data = response.json()
            return data.get("running_bots", [])
        except httpx.HTTPStatusError as e:
            logger.error("Failed to get active bots: %s", e)
            return []
        except Exception as e:
            logger.exception("Error getting active bots: %s", e)
            return []

    def register_meeting_id_mapping(
        self, internal_id: int, platform: str, native_meeting_id: str
    ) -> None:
        """Register a mapping from internal meeting ID to platform:native_id."""
        meeting_key = f"{platform}:{native_meeting_id}"
        self._meeting_id_to_key[internal_id] = meeting_key
        logger.info("Registered meeting ID mapping: %s -> %s", internal_id, meeting_key)

    async def _ensure_ws_connection(self) -> None:
        """Ensure the WebSocket is connected and being listened to."""
        async with self._ws_lock:
            if self._ws_task is None or self._ws_task.done():
                logger.info("Connecting to Vexa WebSocket at %s", self.ws_url)
                self._ws = ProviderWebSocket(f"{self.ws_url}?api_key={self.api_key}")
                await self._ws.open()
                # Only has anything to send after an earlier socket gave up.
                await self._resubscribe(self._ws)
                self._ws_task = asyncio.create_task(
                    self._ws.run(self._ws_session, self._ws_dropped)
                )
                logger.info("Connected to Vexa WebSocket")

    async def _ws_session(self, ws: ProviderWebSocket) -> None:
        """One connection: dispatch its messages until it ends."""
        if ws.connections > 1:
            await self._resubscribe(ws)
        async for data in ws.messages():
            await self._handle_ws_message(data)

    async def _resubscribe(self, ws: ProviderWebSocket) -> None:
        """Subscribe a new connection to the meetings the last one had."""
        for meeting_key in list(self._subscribed_meetings):
            self._pending_subscriptions.append(meeting_key)
            await ws.send(self._subscription_message("subscribe", meeting_key))

    async def _ws_dropped(self, reason: str, retrying: bool) -> bool:
        logger.warning(
            "Vexa WebSocket dropped (%s); %s",
            reason,
            "reconnecting" if retrying else "giving up",
        )
        return True

    @staticmethod
    def _subscription_message(action: str, meeting_key: str) -> str:
        platform, native_id = meeting_key.split(":", 1)
        return json.dumps(
            {
                "action": action,
                "meetings": [{"platform": platform, "native_id": native_id}],
            }
        )

    async def _handle_ws_message(self, data: dict[str, Any]) -> None:
        """Handle incoming WebSocket message."""
        msg_type = data.get("type", "")
        meeting_info = data.get("meeting", {})

        if msg_type == "subscribed":
            meetings_data = data.get("meetings", [])
            logger.info(
                "Received subscribed response: %s, pending: %s",
                meetings_data,
                self._pending_subscriptions,
            )
            if self._pending_subscriptions and meetings_data:
                for i, meeting_item in enumerate(meetings_data):
                    if i < len(self._pending_subscriptions):
                        meeting_key = self._pending_subscriptions[i]
                        if isinstance(meeting_item, dict):
                            internal_id = meeting_item.get("id")
                        else:
                            internal_id = meeting_item
                        if internal_id is not None:
                            self._meeting_id_to_key[internal_id] = meeting_key
                            logger.info(
                                "Mapped internal meeting ID %s to %s",
                                internal_id,
                                meeting_key,
                            )
                self._pending_subscriptions.clear()
            return

        if msg_type == "error":
            logger.error("Vexa WebSocket error: %s", data.get("error", "Unknown error"))
            return

        if msg_type == "pong":
            return

        if msg_type == "transcript":
            # New Vexa WS contract (>= 2026-04):
            #   {type: "transcript", speaker, confirmed: [...], pending: [...],
            #    meeting: {id}, ts}
            # Forward the raw confirmed/pending arrays to the service. The
            # service persists confirmed segments to MongoDB and broadcasts
            # the whole shape (plus playlist_id/version_id) to DNA clients.
            internal_id = meeting_info.get("id")
            meeting_key = self._meeting_id_to_key.get(internal_id)
            if not meeting_key:
                logger.warning(
                    "Received transcript for unknown internal meeting ID: %s",
                    internal_id,
                )
                return

            callback = self._subscribed_meetings.get(meeting_key)
            if callback is None:
                return

            platform, native_id = meeting_key.split(":", 1)
            await callback(
                "transcript.updated",
                {
                    "platform": platform,
                    "meeting_id": native_id,
                    "speaker": data.get("speaker"),
                    "confirmed": data.get("confirmed", []) or [],
                    "pending": data.get("pending", []) or [],
                    "ts": data.get("ts"),
                },
            )
            return

        if msg_type == "meeting.status":
            platform = meeting_info.get("platform", "")
            native_id = meeting_info.get("native_id", "")
            internal_id = meeting_info.get("id")
            meeting_key = f"{platform}:{native_id}"

            if internal_id is not None and meeting_key not in [":", ""]:
                if internal_id not in self._meeting_id_to_key:
                    self._meeting_id_to_key[internal_id] = meeting_key
                    logger.info(
                        "Mapped internal meeting ID %s to %s from status event",
                        internal_id,
                        meeting_key,
                    )

            callback = self._subscribed_meetings.get(meeting_key)
            if callback is None:
                return

            payload = data.get("payload", {})
            raw_status = payload.get("status", "").lower()
            mapped_status = VEXA_STATUS_MAP.get(raw_status, raw_status)
            await callback(
                "bot.status_changed",
                {
                    "platform": platform,
                    "meeting_id": native_id,
                    "status": mapped_status,
                    "timestamp": data.get("ts"),
                },
            )
        else:
            logger.debug("Unhandled Vexa message type: %s", msg_type)

    async def subscribe_to_meeting(
        self,
        platform: str,
        meeting_id: str,
        on_event: EventCallback,
    ) -> None:
        """Subscribe to real-time updates for a meeting."""
        await self._ensure_ws_connection()

        meeting_key = f"{platform}:{meeting_id}"
        self._subscribed_meetings[meeting_key] = on_event
        self._pending_subscriptions.append(meeting_key)

        # While the socket is reconnecting, the new connection subscribes.
        if self._ws is not None and self._ws.is_open:
            await self._ws.send(self._subscription_message("subscribe", meeting_key))
            logger.info("Subscribed to meeting: %s", meeting_key)

    async def unsubscribe_from_meeting(
        self,
        platform: str,
        meeting_id: str,
    ) -> None:
        """Unsubscribe from a meeting's updates."""
        meeting_key = f"{platform}:{meeting_id}"
        self._subscribed_meetings.pop(meeting_key, None)

        if self._ws is not None and self._ws.is_open:
            await self._ws.send(self._subscription_message("unsubscribe", meeting_key))
            logger.info("Unsubscribed from meeting: %s", meeting_key)

    async def close(self):
        """Close the HTTP client and WebSocket connection."""
        if self._ws_task:
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
            self._ws_task = None

        if self._ws:
            await self._ws.close()
            self._ws = None

        if self._client:
            await self._client.aclose()
            self._client = None
