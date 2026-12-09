"""Live audio recordings: audio streamed to DNA and transcribed as it arrives.

A recording joins three things: the client sending audio (a WebSocket), the
provider's ``AudioStream`` transcribing it, and the DNA session the segments
are stored against. It can outlive the client connection that started it, so a
browser that drops off the network carries on where it left off.

Audio only ever passes through: nothing here stores it.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional, Protocol

from dna.glossary_config import get_default_glossary_global
from dna.models.transcription import MeetingMode
from dna.transcription_providers.hotwords import build_hotwords
from dna.transcription_providers.transcription_provider_base import (
    UNKNOWN_SPEAKER,
    AudioStream,
    AudioStreamError,
)

if TYPE_CHECKING:
    from dna.transcription_service import TranscriptionService

logger = logging.getLogger(__name__)

# How long a recording waits for a client whose connection dropped. Longer
# than the web app keeps trying, so it never returns to find its recording
# gone while the backend is still up.
RESUME_GRACE_SECONDS = 90.0


class AudioClient(Protocol):
    """What a recording needs from whoever is sending the audio."""

    async def send_json(self, data: Any) -> None: ...

    async def close(self, code: int = 1000) -> None: ...


@dataclass
class AudioRecording:
    """One recording for a session.

    ``id`` is what a returning client quotes to prove it is the one coming
    back, so the voices already learned (and the speaker numbers users may
    have renamed) are kept.
    """

    id: str
    session_id: str
    stream: Optional[AudioStream] = None
    client: Optional[AudioClient] = None
    # Ends the recording if the client has not come back in time.
    release: Optional[asyncio.Task] = None
    failed: bool = False
    ended: bool = False


async def send_to_client(client: AudioClient, message: dict[str, Any]) -> None:
    """Send a status message, ignoring a client that has already gone."""
    try:
        await client.send_json(message)
    except Exception:
        pass


async def _close_client(client: AudioClient, code: int) -> None:
    try:
        await client.close(code=code)
    except Exception:
        pass


class AudioRecordingManager:
    """Owns the live recordings, one per session.

    A second Start for a session (another tab) takes over rather than mixing
    two microphones.
    """

    def __init__(self, service: "TranscriptionService") -> None:
        self._service = service
        self.recordings: dict[str, AudioRecording] = {}
        self.tasks: set[asyncio.Task] = set()

    def _background(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def open(
        self,
        session_id: str,
        client: AudioClient,
        project_id: Optional[str] = None,
        language: Optional[str] = None,
        max_speakers: Optional[int] = None,
        resume_id: Optional[str] = None,
    ) -> tuple[AudioRecording, bool]:
        """Attach ``client`` to the session's recording.

        Returns the recording and whether it is an earlier one being resumed
        (``resume_id`` named a recording still held). Otherwise any recording
        the session already has is taken over and a new one is returned, not
        yet started: call ``start``.
        """
        recording = self.recordings.get(session_id)
        if (
            recording is not None
            and not recording.ended
            and not recording.failed
            and isinstance(resume_id, str)
            and resume_id == recording.id
        ):
            if recording.release is not None:
                recording.release.cancel()
                recording.release = None
            # The old connection may not have noticed it is dead yet.
            stale, recording.client = recording.client, client
            if stale is not None:
                await _close_client(stale, 1000)
            return recording, True

        if recording is not None:
            previous, recording.client = recording.client, None
            if previous is not None:
                await send_to_client(
                    previous, {"type": "stopped", "reason": "superseded"}
                )
                await _close_client(previous, 1000)
            self._background(self.end(recording))

        recording = AudioRecording(
            id=uuid.uuid4().hex, session_id=session_id, client=client
        )
        self.recordings[session_id] = recording
        recording.stream = await self._open_stream(
            recording, project_id, language, max_speakers
        )
        return recording, False

    async def start(self, recording: AudioRecording) -> None:
        """Start a new recording's transcriber and mark the session in-room.

        Raises ``AudioStreamError`` if the transcriber cannot be used; the
        session is then left untouched.
        """
        assert recording.stream is not None
        try:
            await recording.stream.start()
        except AudioStreamError:
            recording.failed = True
            raise
        await self._service.storage_provider.update_session(
            recording.session_id,
            {
                "meeting_mode": MeetingMode.IN_ROOM.value,
                "transcription_paused": False,
                "transcription_resumed_at": None,
            },
        )

    async def detach(
        self, recording: AudioRecording, client: AudioClient, stopped: bool
    ) -> None:
        """``client``'s connection is over.

        ``stopped`` says it ended on purpose, which ends the recording.
        Otherwise the recording is held for ``RESUME_GRACE_SECONDS`` in case
        the client comes back. Does nothing if another client has since taken
        the recording over (a resume, or a new Start).
        """
        if recording.client is not client:
            return
        recording.client = None
        if stopped or recording.failed:
            await self.end(recording)
        elif not recording.ended:
            logger.info(
                "Audio connection lost; holding the recording: session=%s",
                recording.session_id,
            )
            recording.release = self._background(self._release(recording))

    async def end(self, recording: AudioRecording) -> None:
        """Stop the transcriber and forget the recording. Safe to call twice."""
        if recording.ended:
            return
        recording.ended = True
        release = recording.release
        if release is not None and release is not asyncio.current_task():
            release.cancel()
        if self.recordings.get(recording.session_id) is recording:
            del self.recordings[recording.session_id]
        if recording.stream is not None:
            await recording.stream.stop()
        logger.info("Audio recording stopped: session=%s", recording.session_id)

    async def _release(self, recording: AudioRecording) -> None:
        await asyncio.sleep(RESUME_GRACE_SECONDS)
        if recording.client is None:
            logger.info(
                "Audio recording was not resumed in time: session=%s",
                recording.session_id,
            )
            await self.end(recording)

    async def _hotwords(self, project_id: Optional[str]) -> Optional[str]:
        """Glossary terms for the transcriber, read once when a recording starts.

        A hint only: any failure here must not stop the recording.
        """
        try:
            storage = self._service.storage_provider
            project = (
                await storage.get_project_glossary(project_id) if project_id else None
            )
            return build_hotwords(
                project.content if project else "", get_default_glossary_global()
            )
        except Exception:
            logger.warning("Could not load glossary hotwords", exc_info=True)
            return None

    async def _open_stream(
        self,
        recording: AudioRecording,
        project_id: Optional[str],
        language: Optional[str],
        max_speakers: Optional[int],
    ) -> AudioStream:
        """Open the provider's stream for a recording.

        Its callbacks go through ``recording`` rather than a client, so they
        keep working while no client is attached.
        """
        service = self._service
        storage = service.storage_provider
        session_id = recording.session_id

        # Where each segment was stored, so a later speaker correction goes
        # back to the same version even after the review has moved on.
        stored_under: dict[str, tuple[str, str]] = {}

        async def on_transcript(confirmed: list, pending: list) -> None:
            if confirmed:
                current = await storage.get_session(session_id)
                if (
                    current
                    and current.in_review_playlist_id
                    and current.in_review_version_id
                ):
                    for seg in confirmed:
                        stored_under.setdefault(
                            seg["segment_id"],
                            (
                                current.in_review_playlist_id,
                                current.in_review_version_id,
                            ),
                        )
            # Same path as extension frames, so pause/resume, rename rules and
            # edit protection apply unchanged.
            await service.ingest_extension_transcript(
                {
                    "session_id": session_id,
                    "speaker": UNKNOWN_SPEAKER,
                    "confirmed": confirmed,
                    "pending": pending,
                    "ts": datetime.now(timezone.utc).isoformat(),
                }
            )

        async def on_relabel(segments: list) -> None:
            by_version: dict[tuple[str, str], list] = {}
            for seg in segments:
                location = stored_under.get(seg["segment_id"])
                if location is not None:
                    by_version.setdefault(location, []).append(seg)
            for (playlist_id, version_id), group in by_version.items():
                await service.relabel_segments(
                    session_id, playlist_id, version_id, group
                )

        async def on_status(message: dict) -> None:
            client = recording.client
            if client is not None:
                await send_to_client(client, message)
            if message.get("type") != "error":
                return
            recording.failed = True
            if client is not None:
                # Whoever owns the connection ends the recording when it
                # sees the close.
                await _close_client(client, 1011)
            else:
                # Called from inside the stream, which cannot stop itself.
                self._background(self.end(recording))

        provider = service.provider_for(MeetingMode.IN_ROOM)
        return await provider.open_audio_stream(
            session_id=session_id,
            on_transcript=on_transcript,
            on_status=on_status,
            on_relabel=on_relabel,
            language=language,
            hotwords=await self._hotwords(project_id),
            max_speakers=max_speakers,
        )
