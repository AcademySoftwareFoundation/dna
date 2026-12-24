"""Sound for a recording from the session's live audio.

A sender that records only the picture (RV with its microphone left alone)
can ask for the recording's sound to come from the audio already streaming
to DNA for transcription: the browser microphone of whoever is running the
review. While such a recording runs, the samples that arrive on the
session's audio socket are also written to a file; when it stops, that file
becomes the recording's audio, placed on its timeline by when the samples
arrived.

This is the one place DNA writes review audio to disk. It happens only for a
recording that asked for it, under the recording feature flag, and the file
ends up in the recording's own folder.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from dna.models.recording_session import (
    SERVER_CLOCK,
    RecordingPart,
    RecordingSession,
    RecordingTrack,
    TrackKind,
)
from dna.recording.paths import recording_root
from dna.storage_providers.storage_provider_base import StorageProviderBase

logger = logging.getLogger(__name__)

# The live audio socket's format: 16 kHz mono little-endian float32.
SAMPLE_RATE = 16000
SAMPLE_BYTES = 4
RAW_SUFFIX = ".f32"

LIVE_AUDIO_TRACK_ID = "live-audio"
# Uploaded media is numbered from 0; the live audio sits apart from it.
LIVE_AUDIO_PART_INDEX = -1
SPOOL_FOLDER = ".live-audio"

# A pause in the stream longer than this is written as silence, so sound
# after it stays in step with the picture.
GAP_SECONDS = 0.5


def live_audio_track() -> RecordingTrack:
    return RecordingTrack(
        id=LIVE_AUDIO_TRACK_ID, kind=TrackKind.AUDIO, role="mic", clock=SERVER_CLOCK
    )


def spool_path(recording_id: str) -> Path:
    """Where a recording's live audio is written while it is being recorded.

    The recording has no folder of its own until its media arrives.
    """
    return recording_root() / SPOOL_FOLDER / f"{recording_id}{RAW_SUFFIX}"


def seconds_of(byte_count: int) -> float:
    return byte_count / (SAMPLE_RATE * SAMPLE_BYTES)


class LiveAudioCapture:
    """Writes one recording's live audio to a file as it arrives."""

    def __init__(
        self,
        recording_id: str,
        path: Path,
        t0: datetime,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.recording_id = recording_id
        self.path = path
        self._t0 = t0
        self._now = now
        self._monotonic = monotonic
        self._file = None
        self._first_at: Optional[float] = None
        self.start = 0.0  # recording time of the first sample
        self.bytes_written = 0

    def feed(self, chunk: bytes) -> None:
        """Write samples that have just arrived. Never raises."""
        try:
            if self._file is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._file = open(self.path, "wb")
            length = seconds_of(len(chunk))
            arrived = self._monotonic()
            if self._first_at is None:
                # The samples ended now, so they began this long ago.
                self._first_at = arrived - length
                since_t0 = (self._now() - self._t0).total_seconds() - length
                self.start = max(since_t0, 0.0)
            else:
                expected = arrived - self._first_at - length
                gap = expected - seconds_of(self.bytes_written)
                if gap > GAP_SECONDS:
                    silence = int(gap * SAMPLE_RATE) * SAMPLE_BYTES
                    self._file.write(bytes(silence))
                    self.bytes_written += silence
            self._file.write(chunk)
            self.bytes_written += len(chunk)
        except OSError:
            logger.exception(
                "Could not save live audio of recording %s", self.recording_id
            )

    def close(self) -> None:
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
            self._file = None

    def discard(self) -> None:
        self.close()
        self.path.unlink(missing_ok=True)


# The capture running for each DNA session, in this process's memory like
# the audio streams themselves.
_captures: dict[str, LiveAudioCapture] = {}


def open_capture(recording: RecordingSession) -> LiveAudioCapture:
    """Start keeping the session's live audio for ``recording``."""
    earlier = _captures.pop(recording.session_id, None)
    if earlier is not None:  # a recording that was never stopped
        earlier.close()
    capture = LiveAudioCapture(recording.id, spool_path(recording.id), recording.t0)
    _captures[recording.session_id] = capture
    return capture


def feed(session_id: str, chunk: bytes) -> None:
    """Hand on audio that arrived for a session; a no-op unless it is wanted."""
    capture = _captures.get(session_id)
    if capture is not None:
        capture.feed(chunk)


def capturing(session_id: str) -> bool:
    return session_id in _captures


async def finish_capture(
    storage: StorageProviderBase, recording: RecordingSession
) -> RecordingSession:
    """Close a stopped recording's live audio and make it the recording's.

    Returns the recording, updated if there was audio. A recording that
    asked for live audio but got none (nobody's microphone was streaming)
    simply has no sound.
    """
    capture = _captures.get(recording.session_id)
    if capture is None or capture.recording_id != recording.id:
        return recording
    del _captures[recording.session_id]
    capture.close()
    if capture.bytes_written == 0:
        capture.discard()
        return recording
    part = RecordingPart(
        index=LIVE_AUDIO_PART_INDEX,
        path=str(capture.path),
        track_ids=[LIVE_AUDIO_TRACK_ID],
        start=capture.start,
        duration=seconds_of(capture.bytes_written),
    )
    parts = [p for p in recording.parts if p.index != part.index] + [part]
    parts.sort(key=lambda p: p.index)
    updated = await storage.update_recording_session(
        recording.id, {"parts": [p.model_dump() for p in parts]}
    )
    return updated or recording


def reset_captures() -> None:
    for capture in _captures.values():
        capture.close()
    _captures.clear()
