"""WhisperLive transcription provider: audio DNA is given, transcribed live."""

from typing import Optional

from dna.meeting_mode import in_room_speaker_detection_enabled
from dna.transcription_providers.transcription_provider_base import (
    AudioStream,
    RelabelCallback,
    StatusCallback,
    TranscriptCallback,
    TranscriptionProviderBase,
)
from dna.transcription_providers.whisperlive.embedding import (
    SpeakerEmbedder,
    speaker_embedding_url,
)
from dna.transcription_providers.whisperlive.relay import InRoomRelay


class WhisperLiveTranscriptionProvider(TranscriptionProviderBase):
    """Transcribes an audio stream with a WhisperLive server.

    The provider for in-room meetings. It has no bot to send to a call, so
    only ``open_audio_stream`` is implemented; each stream is one
    ``InRoomRelay`` holding its own WhisperLive connection.

    Configured by ``WHISPERLIVE_URL``, ``WHISPERLIVE_MODEL`` and
    ``WHISPERLIVE_API_KEY``; speaker detection by
    ``DNA_IN_ROOM_SPEAKER_DETECTION``, ``DNA_IN_ROOM_SPEAKER_THRESHOLD`` and
    ``SPEAKER_EMBEDDING_URL``.
    """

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
        return InRoomRelay(
            session_id=session_id,
            on_transcript=on_transcript,
            on_status=on_status,
            language=language,
            hotwords=hotwords,
            max_speakers=max_speakers,
            embedder=self._embedder(),
            on_relabel=on_relabel,
        )

    @staticmethod
    def _embedder() -> Optional[SpeakerEmbedder]:
        """Voice embedding client, when speaker detection is on and one is configured."""
        url = speaker_embedding_url()
        if url is None or not in_room_speaker_detection_enabled():
            return None
        return SpeakerEmbedder(url)
