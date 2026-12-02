"""Transcription Provider Base.

Abstract base class for transcription providers and factory function.
"""

import os
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Coroutine, Optional

from dna.models.stored_segment import StoredSegment
from dna.models.transcription import (
    DEFAULT_TRANSCRIPTION_LANGUAGE,
    DEFAULT_TRANSCRIPTION_LANGUAGES,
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


def get_transcription_provider() -> TranscriptionProviderBase:
    """Factory function to get the configured transcription provider."""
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
