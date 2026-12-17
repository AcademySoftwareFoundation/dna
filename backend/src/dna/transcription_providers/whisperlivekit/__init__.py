"""WhisperLiveKit transcription provider.

Audio DNA is given directly (an in-room microphone, streamed by a client over
``/ws/sessions/{id}/audio``) is relayed to a WhisperLiveKit server, which
transcribes it and labels the speakers. Its lines are handed back through the
stream's callbacks.
"""

from dna.transcription_providers.whisperlivekit.provider import (
    WhisperLiveKitTranscriptionProvider,
)
from dna.transcription_providers.whisperlivekit.stream import (
    WhisperLiveKitConfig,
    WhisperLiveKitStream,
)

__all__ = [
    "WhisperLiveKitConfig",
    "WhisperLiveKitStream",
    "WhisperLiveKitTranscriptionProvider",
]
