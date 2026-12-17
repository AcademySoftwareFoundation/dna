"""Transcription Provider Base.

Abstract base class for transcription providers and factory function.
"""

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Awaitable
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Coroutine, Optional

import websockets

from dna.models.stored_segment import StoredSegment
from dna.models.transcription import (
    DEFAULT_TRANSCRIPTION_LANGUAGE,
    DEFAULT_TRANSCRIPTION_LANGUAGES,
    MeetingMode,
    TranscriptionLanguagesResponse,
)

if TYPE_CHECKING:
    from dna.models.transcription import (
        BotSession,
        BotStatus,
        Platform,
        Transcript,
    )

logger = logging.getLogger(__name__)

# Fields that exist on a stored segment only while it carries a user edit.
_SEGMENT_EDIT_FIELDS = ("original", "edited_at", "edited_by")

EventCallback = Callable[[str, dict[str, Any]], Coroutine[Any, Any, None]]

# Audio stream callbacks. Segments are dicts in the shape the extension
# ingest route takes (``segment_id``, ``text``, ``speaker``, times).
TranscriptCallback = Callable[
    [list[dict[str, Any]], list[dict[str, Any]]], Awaitable[None]
]
StatusCallback = Callable[[dict[str, Any]], Awaitable[None]]
RelabelCallback = Callable[[list[dict[str, Any]]], Awaitable[None]]

# Attribution for speech whose speaker is not (or not yet) known.
UNKNOWN_SPEAKER = "Speaker"


class AudioStreamError(Exception):
    """An audio stream cannot transcribe; the message is safe to show a user."""


class AudioStream:
    """One live audio stream being transcribed by a provider.

    Returned by ``TranscriptionProviderBase.open_audio_stream``. Audio is
    16 kHz mono little-endian float32 PCM. Nothing a stream is fed may be
    written to disk: audio is transcribed and discarded.
    """

    async def start(self) -> None:
        """Connect and wait until audio can be fed.

        Raises ``AudioStreamError`` if the transcriber cannot be used.
        """
        raise NotImplementedError()

    def feed(self, chunk: bytes) -> None:
        """Hand over a chunk of audio. Must not block."""
        raise NotImplementedError()

    async def stop(self) -> None:
        """Finish, delivering whatever was said up to this point."""
        raise NotImplementedError()


# Why a provider's WebSocket stopped; safe to show a user.
SERVER_CLOSED = "The transcription server closed the connection."
SERVER_UNREACHABLE = "Could not reach the transcription server."


class ProviderWebSocket:
    """A provider's JSON WebSocket: connect, receive, reconnect and close.

    Shared by every provider that talks to its transcriber over a socket, so
    each one only writes what it sends and what it does with a message.
    """

    def __init__(
        self,
        url: str,
        headers: Optional[dict[str, str]] = None,
        connect: Optional[Callable[..., Awaitable[Any]]] = None,
        delays: tuple[float, ...] = (0.5, 2.0, 5.0),
        healthy_seconds: float = 30.0,
    ) -> None:
        self.url = url
        self.headers = headers
        # Waits between reconnect attempts. A connection that lasted
        # ``healthy_seconds`` gets the full set again when it later drops.
        self.delays = delays
        self.healthy_seconds = healthy_seconds
        # How many connections have been opened, this one included.
        self.connections = 0
        self._connect = connect
        self._ws: Any = None

    @property
    def is_open(self) -> bool:
        return self._ws is not None

    async def open(self) -> None:
        kwargs: dict[str, Any] = {"max_size": None}
        if self.headers:
            kwargs["extra_headers"] = self.headers
        self._ws = await (self._connect or websockets.connect)(self.url, **kwargs)
        self.connections += 1

    async def send(self, data: str | bytes) -> None:
        await self._ws.send(data)

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        """The server's JSON object messages; anything else is skipped."""
        async for raw in self._ws:
            try:
                message = json.loads(raw)
            except (TypeError, ValueError):
                logger.debug("Skipping a WebSocket message that is not JSON")
                continue
            if isinstance(message, dict):
                yield message

    async def close(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass

    async def run(
        self,
        session: Callable[["ProviderWebSocket"], Awaitable[None]],
        on_drop: Callable[[str, bool], Awaitable[bool]],
        fatal: tuple[type[BaseException], ...] = (),
    ) -> None:
        """Keep a connection open, reconnecting with backoff when it drops.

        ``session(socket)`` runs once per connection and returns or raises
        when it ends. ``on_drop(reason, retrying)`` is then told why, and
        whether another attempt is left; returning False stops here. An
        exception in ``fatal`` is the server refusing, so it is raised
        rather than retried.
        """
        attempt = 0
        while True:
            connected_at = time.monotonic()
            try:
                if not self.is_open:
                    await self.open()
                try:
                    await session(self)
                finally:
                    await self.close()
                reason = SERVER_CLOSED
            except fatal:
                raise
            except Exception as e:
                logger.warning("Provider WebSocket failed: %s", e)
                reason = SERVER_UNREACHABLE

            if time.monotonic() - connected_at >= self.healthy_seconds:
                attempt = 0
            retrying = attempt < len(self.delays)
            if not await on_drop(reason, retrying) or not retrying:
                return
            await asyncio.sleep(self.delays[attempt])
            attempt += 1


class TranscriptionProviderBase:
    """Abstract base class for transcription providers."""

    @staticmethod
    def build_transcript_text(segments: list[StoredSegment]) -> str:
        """Format stored segments as newline-separated ``Speaker: text`` lines."""
        if not segments:
            return "No transcript available."
        lines: list[str] = []
        for segment in segments:
            speaker = segment.speaker or "Unknown"
            lines.append(f"{speaker}: {segment.text}")
        return "\n".join(lines)

    @staticmethod
    def segment_original_speaker(doc: dict[str, Any]) -> Optional[str]:
        """The transcriber's attribution for a stored segment document."""
        if doc.get("edited_at") is not None:
            return (doc.get("original") or {}).get("speaker")
        return doc.get("speaker")

    @staticmethod
    def speaker_rename_update(
        doc: dict[str, Any],
        original: str,
        name: str,
        edited_by: str,
        now: datetime,
    ) -> Optional[dict[str, Any]]:
        """MongoDB update that applies a speaker rename rule to one segment.

        A rule ("apply to all") maps a transcriber's speaker attribution (a
        participant name, or a diarization label such as ``Speaker 1``) to the
        name a user chose. Rules live on the DNA session, are applied to the
        segments already stored for its playlists, and to new segments as they
        arrive. Matching is always on the *original* attribution, never the
        displayed name, so a rule can be changed or removed later.

        This is shared by every provider, including segments that arrive
        through the extension ingest route rather than a provider instance.

        ``name == original`` removes the rule's effect. Returns None when the
        segment is out of scope:

        - its original attribution is a different speaker;
        - a user reverted it, which exempts it from rules;
        - a user set its speaker by hand to something else (a misattributed line
          they already fixed).
        """
        source = doc.get("speaker_source")
        if source == "exempt":
            return None
        if TranscriptionProviderBase.segment_original_speaker(doc) != original:
            return None

        edited = doc.get("edited_at") is not None
        from_rule = source == "rule"

        if name == original:
            if not from_rule:
                return None
            if doc.get("text") == (doc.get("original") or {}).get("text"):
                # The rule was the segment's only edit: back to untouched.
                return {
                    "$set": {"speaker": original, "updated_at": now},
                    "$unset": {
                        **{field: "" for field in _SEGMENT_EDIT_FIELDS},
                        "speaker_source": "",
                    },
                }
            return {
                "$set": {"speaker": original, "updated_at": now},
                "$unset": {"speaker_source": ""},
            }

        if not edited:
            return {
                "$set": {
                    "original": {"text": doc.get("text"), "speaker": original},
                    "speaker": name,
                    "edited_at": now,
                    "edited_by": edited_by,
                    "speaker_source": "rule",
                    "updated_at": now,
                }
            }

        if from_rule and doc.get("speaker") == name:
            return None
        if from_rule or doc.get("speaker") == original:
            return {
                "$set": {"speaker": name, "speaker_source": "rule", "updated_at": now}
            }
        return None

    async def dispatch_bot(
        self,
        platform: "Platform",
        meeting_id: str,
        playlist_id: str,
        passcode: Optional[str] = None,
        bot_name: Optional[str] = None,
        language: Optional[str] = None,
        meeting_url: Optional[str] = None,
    ) -> "BotSession":
        """Dispatch a bot to join a meeting and start transcription."""
        raise NotImplementedError()

    async def open_audio_stream(
        self,
        session_id: str,
        on_transcript: TranscriptCallback,
        on_status: StatusCallback,
        on_relabel: Optional[RelabelCallback] = None,
        language: Optional[str] = None,
        hotwords: Optional[str] = None,
    ) -> AudioStream:
        """Open a stream that transcribes audio DNA is given directly.

        For providers that transcribe a microphone (in-room meetings) rather
        than joining a call. The stream is returned unstarted.

        - ``on_transcript(confirmed, pending)``: segments as they are
          transcribed; ``confirmed`` are final, ``pending`` may still change.
        - ``on_status(message)``: ``{"type": "transcriber", "status":
          "reconnecting" | "ready"}`` while the provider recovers on its own,
          and ``{"type": "error", "error": "..."}`` when it cannot continue.
        - ``on_relabel(segments)``: confirmed segments whose speaker the
          provider has since changed its mind about.
        - ``language``: ISO 639-1 code, or None to auto-detect.
        - ``hotwords``: terms the transcriber should favour, comma separated.
        """
        raise NotImplementedError()

    async def stop_bot(self, platform: "Platform", meeting_id: str) -> bool:
        """Stop a bot that is currently in a meeting."""
        raise NotImplementedError()

    async def get_bot_status(
        self, platform: "Platform", meeting_id: str
    ) -> "BotStatus":
        """Get the current status of a bot."""
        raise NotImplementedError()

    async def get_transcript(
        self, platform: "Platform", meeting_id: str
    ) -> "Transcript":
        """Get the full transcript for a meeting."""
        raise NotImplementedError()

    async def subscribe_to_meeting(
        self,
        platform: str,
        meeting_id: str,
        on_event: EventCallback,
    ) -> None:
        """Subscribe to real-time updates for a meeting."""
        raise NotImplementedError()

    async def unsubscribe_from_meeting(
        self,
        platform: str,
        meeting_id: str,
    ) -> None:
        """Unsubscribe from a meeting's updates."""
        raise NotImplementedError()

    async def get_active_bots(self) -> list[dict[str, Any]]:
        """Get list of active bots for the current user.

        Returns a list of dicts with at least:
        - platform: str
        - native_meeting_id: str
        - status: str
        - meeting_id: int (internal ID, optional)
        """
        raise NotImplementedError()

    async def get_transcription_languages(self) -> TranscriptionLanguagesResponse:
        """Languages this provider can be asked to transcribe in.

        The default is a static Whisper subset. Providers whose backend can
        report the loaded model's languages should override this so the
        Settings dropdown reflects what the deployment actually supports.
        """
        return TranscriptionLanguagesResponse(
            languages=list(DEFAULT_TRANSCRIPTION_LANGUAGES),
            default=DEFAULT_TRANSCRIPTION_LANGUAGE,
        )

    def register_meeting_id_mapping(
        self, internal_id: int, platform: str, native_meeting_id: str
    ) -> None:
        """Register a mapping from internal meeting ID to platform:native_id.

        This is used for recovery when resubscribing to active meetings.
        """
        pass

    async def close(self):
        """Clean up any resources."""
        pass


def get_in_room_transcription_provider() -> TranscriptionProviderBase:
    """The provider for in-room meetings, from ``IN_ROOM_TRANSCRIPTION_PROVIDER``.

    It must implement ``open_audio_stream``.
    """
    provider_type = os.getenv("IN_ROOM_TRANSCRIPTION_PROVIDER", "whisperlivekit")

    if provider_type == "whisperlivekit":
        from dna.transcription_providers.whisperlivekit import (
            WhisperLiveKitTranscriptionProvider,
        )

        return WhisperLiveKitTranscriptionProvider()

    raise ValueError(f"Unknown in-room transcription provider: {provider_type}")


def get_transcription_provider(
    mode: MeetingMode = MeetingMode.VIDEO_CONFERENCE,
) -> TranscriptionProviderBase:
    """Factory function to get the transcription provider for a meeting mode.

    A deployment can offer both modes at once, each with its own provider:
    ``TRANSCRIPTION_PROVIDER`` for video conferences and
    ``IN_ROOM_TRANSCRIPTION_PROVIDER`` for in-room meetings.
    """
    if mode == MeetingMode.IN_ROOM:
        return get_in_room_transcription_provider()

    provider_type = os.getenv("TRANSCRIPTION_PROVIDER", "vexa")

    if provider_type == "vexa":
        from dna.transcription_providers.vexa import VexaTranscriptionProvider

        return VexaTranscriptionProvider()

    if provider_type in ("browser_extension", "extension"):
        from dna.transcription_providers.extension import (
            ExtensionTranscriptionProvider,
        )

        return ExtensionTranscriptionProvider()

    raise ValueError(f"Unknown transcription provider: {provider_type}")
