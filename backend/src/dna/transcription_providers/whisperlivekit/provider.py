"""WhisperLiveKit transcription provider: audio DNA is given, transcribed live."""

from typing import Optional

from dna.transcription_providers.transcription_provider_base import (
    AudioStream,
    RelabelCallback,
    StatusCallback,
    TranscriptCallback,
    TranscriptionProviderBase,
)
from dna.transcription_providers.whisperlivekit.stream import WhisperLiveKitStream


class WhisperLiveKitTranscriptionProvider(TranscriptionProviderBase):
    """Transcribes an audio stream with a WhisperLiveKit server.

    The provider for in-room meetings. It has no bot to send to a call, so
    only ``open_audio_stream`` is implemented. The server transcribes and
    labels speakers; DNA passes its results on.

    Configured by ``WHISPERLIVEKIT_URL`` and ``WHISPERLIVEKIT_API_TOKEN``;
    ``DNA_IN_ROOM_SPEAKER_DETECTION=false`` ignores the server's speakers.
    The model, and whether the server diarizes at all, are set where the
    server is started, not per recording.
    """

    async def open_audio_stream(
        self,
        session_id: str,
        on_transcript: TranscriptCallback,
        on_status: StatusCallback,
        on_relabel: Optional[RelabelCallback] = None,
        language: Optional[str] = None,
        hotwords: Optional[str] = None,
    ) -> AudioStream:
        return WhisperLiveKitStream(
            session_id=session_id,
            on_transcript=on_transcript,
            on_status=on_status,
            on_relabel=on_relabel,
            language=language,
            hotwords=hotwords,
        )
