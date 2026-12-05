"""In-room transcription: microphone audio from a client, relayed to WhisperLive.

Clients stream 16 kHz mono float32 PCM over ``/ws/sessions/{id}/audio``. The
backend forwards it to a WhisperLive server and feeds the resulting segments
through the same store-and-broadcast path as every other transcript source.
"""

from dna.in_room.embedding import SpeakerEmbedder, speaker_embedding_url
from dna.in_room.hotwords import build_hotwords
from dna.in_room.relay import InRoomRelay, InRoomRelayError, WhisperLiveConfig
from dna.in_room.segments import IN_ROOM_SPEAKER, SegmentMapper, SpeakerLabeler
from dna.in_room.speakers import SpeakerTracker

__all__ = [
    "IN_ROOM_SPEAKER",
    "InRoomRelay",
    "InRoomRelayError",
    "SegmentMapper",
    "SpeakerEmbedder",
    "SpeakerLabeler",
    "SpeakerTracker",
    "WhisperLiveConfig",
    "build_hotwords",
    "speaker_embedding_url",
]
