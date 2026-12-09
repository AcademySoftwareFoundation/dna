"""Transcription Provider Base.

Abstract base class for transcription providers and factory function.
"""

import os
from collections.abc import Awaitable
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Coroutine, Optional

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
        max_speakers: Optional[int] = None,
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
        - ``max_speakers``: how many people are speaking, when known.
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
    provider_type = os.getenv("IN_ROOM_TRANSCRIPTION_PROVIDER", "whisperlive")

    if provider_type == "whisperlive":
        from dna.transcription_providers.whisperlive import (
            WhisperLiveTranscriptionProvider,
        )

        return WhisperLiveTranscriptionProvider()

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
