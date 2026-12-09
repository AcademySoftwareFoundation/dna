"""Relay one in-room audio stream to WhisperLive and hand back its segments.

Protocol (checked against WhisperLive 0.10 ``server.py`` / ``backend/base.py``):
the client opens a WebSocket, sends one JSON options message, waits for
``{"message": "SERVER_READY"}``, then sends raw float32 PCM frames. The server
answers with ``{"segments": [...]}`` messages, ``{"status": "WAIT"}`` when it
is full, and ``{"message": "DISCONNECT"}`` when the connection has outlived
its ``--max_connection_time``. The options may also carry ``hotwords`` and
``enable_diarization``; with the latter, completed segments gain a ``speaker``.
"""

import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import websockets

from dna.transcription_providers.transcription_provider_base import (
    AudioStream,
    AudioStreamError,
    RelabelCallback,
    StatusCallback,
    TranscriptCallback,
)
from dna.transcription_providers.whisperlive.audio_window import (
    SAMPLE_RATE,
    AudioWindow,
)
from dna.transcription_providers.whisperlive.embedding import SpeakerEmbedder
from dna.transcription_providers.whisperlive.segments import (
    SegmentMapper,
    SpeakerLabeler,
)
from dna.transcription_providers.whisperlive.speakers import SpeakerTracker

logger = logging.getLogger(__name__)

# Earlier speaker labels are reconsidered after this many new segments, and
# once more when the recording ends.
REFINE_EVERY_SEGMENTS = 3

# Shorter than this there is too little voice to embed.
MIN_EMBED_SECONDS = 0.5

# 100 ms chunks, so this is about 30 s of audio held while WhisperLive is slow
# or reconnecting. Beyond that the oldest audio is dropped: capture must never
# be blocked by the transcriber.
MAX_QUEUED_CHUNKS = 300

# The first connection after a WhisperLive restart downloads and loads the
# model before answering, which can take minutes on a CPU-only host.
READY_TIMEOUT_SECONDS = 180.0

RECONNECT_DELAYS_SECONDS = (0.5, 2.0, 5.0)

# A connection that lasted at least this long counts as healthy, so a later
# drop gets the full set of reconnect attempts again.
HEALTHY_CONNECTION_SECONDS = 30.0

# WhisperLive runs a few seconds behind the audio, so the words spoken just
# before Stop have not come back yet. After Stop the connection is held open
# until results have been quiet for DRAIN_QUIET_SECONDS, or DRAIN_MAX_SECONDS
# at most.
DRAIN_QUIET_SECONDS = 2.5
DRAIN_MAX_SECONDS = 10.0


def _env_float(name: str) -> float | None:
    try:
        return float(os.getenv(name, ""))
    except ValueError:
        return None


class InRoomRelayError(AudioStreamError):
    """The relay cannot transcribe; the message is safe to show to a user."""


@dataclass
class WhisperLiveConfig:
    url: str = field(
        default_factory=lambda: os.getenv("WHISPERLIVE_URL", "ws://whisperlive:9090")
    )
    model: str = field(default_factory=lambda: os.getenv("WHISPERLIVE_MODEL", "small"))
    # Only for servers started with --api_key.
    api_key: str | None = field(
        default_factory=lambda: os.getenv("WHISPERLIVE_API_KEY") or None
    )
    # Ask WhisperLive to tell voices apart. It compares voices in memory for
    # the length of one connection and keeps nothing afterwards. A server
    # without the optional pyannote.audio dependency ignores the request and
    # every segment stays "Speaker".
    speaker_detection: bool = field(
        default_factory=lambda: os.getenv("DNA_IN_ROOM_SPEAKER_DETECTION", "")
        .strip()
        .lower()
        not in ("0", "false", "no", "off")
    )
    # How alike two voices must be (0-1) to count as the same speaker. Lower
    # merges more readily; unset uses WhisperLive's default (0.55).
    speaker_threshold: float | None = field(
        default_factory=lambda: _env_float("DNA_IN_ROOM_SPEAKER_THRESHOLD")
    )


class InRoomRelay(AudioStream):
    """Owns the WhisperLive connection for one recording.

    ``feed`` never blocks. Audio is queued and a background task forwards it,
    reconnecting when WhisperLive drops the connection; segments already
    transcribed are kept and timestamps restart from the reconnect time.

    Speakers are told apart in one of two ways. With an ``embedder`` that is
    reachable, DNA decides itself: each completed segment's audio is embedded
    and a ``SpeakerTracker`` groups the embeddings, revisiting earlier labels
    as it learns the voices (corrections go to ``on_relabel``). Otherwise
    WhisperLive's built-in diarization is requested and its labels are used
    as they come.
    """

    def __init__(
        self,
        session_id: str,
        on_transcript: TranscriptCallback,
        on_status: StatusCallback,
        language: str | None = None,
        config: WhisperLiveConfig | None = None,
        connect: Callable[..., Awaitable[Any]] | None = None,
        hotwords: str | None = None,
        max_speakers: int | None = None,
        embedder: SpeakerEmbedder | None = None,
        on_relabel: RelabelCallback | None = None,
    ) -> None:
        self.session_id = session_id
        self.language = language or None
        self.hotwords = hotwords or None
        # How many people are in the room, when the user said. WhisperLive
        # then stops inventing speakers past that number and gives further
        # segments to the closest voice it already knows.
        self.max_speakers = max_speakers
        self.config = config or WhisperLiveConfig()
        self._labeler = SpeakerLabeler() if self.config.speaker_detection else None
        self._embedder = embedder
        self._on_relabel = on_relabel
        self._tracker: SpeakerTracker | None = None
        self._window: AudioWindow | None = None
        # Segments the tracker has labelled, kept so a corrected label can be
        # sent again with the rest of the segment unchanged.
        self._labelled: dict[str, dict[str, Any]] = {}
        self._since_refine = 0
        self.dropped_chunks = 0
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._connect = connect or websockets.connect
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=MAX_QUEUED_CHUNKS)
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[None] | None = None
        self._stopping = False
        self._mapper: SegmentMapper | None = None
        self._connections = 0
        self._last_result_at = 0.0

    async def start(self) -> None:
        """Connect and wait until WhisperLive is ready for audio.

        Raises ``InRoomRelayError`` if it cannot be reached or refuses.
        """
        if (
            self.config.speaker_detection
            and self._embedder is not None
            and await self._embedder.available()
        ):
            self._tracker = SpeakerTracker(
                self.config.speaker_threshold, self.max_speakers
            )
            self._labeler = None
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run())
        try:
            await asyncio.wait_for(
                asyncio.shield(self._ready), timeout=READY_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            await self.stop()
            raise InRoomRelayError(
                "The transcription server did not become ready in time."
            ) from None
        except InRoomRelayError:
            await self.stop()
            raise

    def feed(self, chunk: bytes) -> None:
        """Queue a float32 PCM chunk, dropping the oldest if the queue is full."""
        if self._stopping:
            return
        if self._queue.full():
            self._queue.get_nowait()
            self.dropped_chunks += 1
        self._queue.put_nowait(chunk)

    async def stop(self) -> None:
        """End the recording, keeping what was said right up to this point.

        No more audio is accepted, but audio already queued is still sent and
        the transcriber is given a moment to catch up before the connection
        closes. Whatever is still in progress then is stored as it stands.
        """
        if self._stopping:
            return
        self._stopping = True
        task = self._task
        if task is not None and not task.done():
            await self._drain(task)
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await self._flush()
        self._window = None
        self._labelled.clear()
        self._tracker = None
        if self._embedder is not None:
            await self._embedder.close()
        if self.dropped_chunks:
            logger.warning(
                "In-room session %s dropped %d audio chunk(s) while the "
                "transcriber was behind",
                self.session_id,
                self.dropped_chunks,
            )

    async def _drain(self, task: "asyncio.Task[None]") -> None:
        if self._mapper is None:
            # Never got as far as sending audio; nothing can be on its way.
            return
        deadline = time.monotonic() + DRAIN_MAX_SECONDS
        self._last_result_at = time.monotonic()
        while not task.done():
            now = time.monotonic()
            quiet = now - self._last_result_at >= DRAIN_QUIET_SECONDS
            if now >= deadline or (self._queue.empty() and quiet):
                return
            await asyncio.sleep(min(0.05, DRAIN_QUIET_SECONDS))

    async def _flush(self) -> None:
        mapper, self._mapper = self._mapper, None
        if mapper is None:
            return
        promoted = mapper.flush()
        if promoted:
            try:
                await self._label(mapper, promoted)
                await self._on_transcript(promoted, [])
            except Exception:
                logger.exception("Failed to store final in-room segments")
        await self._refine(mapper)

    def _fail_start(self, error: InRoomRelayError) -> bool:
        """Report a failure to ``start`` if it is still waiting. True if it was."""
        if self._ready is not None and not self._ready.done():
            self._ready.set_exception(error)
            return True
        return False

    async def _run(self) -> None:
        attempt = 0
        while True:
            connected_at = time.monotonic()
            try:
                await self._run_connection()
                reason = "The transcription server closed the connection."
            except InRoomRelayError as e:
                # A refusal (server full) will not improve by retrying at once.
                if not self._fail_start(e):
                    await self._on_status({"type": "error", "error": str(e)})
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(
                    "WhisperLive connection for session %s failed: %s",
                    self.session_id,
                    e,
                )
                reason = "Could not reach the transcription server."

            await self._flush()
            if self._stopping:
                return
            # Never retry the very first connection: Start should fail fast
            # with a clear message when WhisperLive is not running.
            if self._fail_start(InRoomRelayError(reason)):
                return
            if time.monotonic() - connected_at >= HEALTHY_CONNECTION_SECONDS:
                attempt = 0
            if attempt >= len(RECONNECT_DELAYS_SECONDS):
                await self._on_status({"type": "error", "error": reason})
                return
            await self._on_status({"type": "transcriber", "status": "reconnecting"})
            await asyncio.sleep(RECONNECT_DELAYS_SECONDS[attempt])
            attempt += 1

    async def _run_connection(self) -> None:
        # Unique per connection: segment ids are namespaced by it, and offsets
        # restart from zero on every reconnect.
        self._connections += 1
        uid = f"dna-{self.session_id}-{int(time.time() * 1000)}-{self._connections}"
        kwargs: dict[str, Any] = {"max_size": None}
        if self.config.api_key:
            kwargs["extra_headers"] = {"Authorization": f"Bearer {self.config.api_key}"}
        ws = await self._connect(self.config.url, **kwargs)
        try:
            await ws.send(json.dumps(self._options(uid)))
            server_ready = asyncio.Event()
            receiver = asyncio.create_task(self._receive(ws, uid, server_ready))
            sender = asyncio.create_task(self._send(ws, uid, server_ready))
            try:
                done, _ = await asyncio.wait(
                    {receiver, sender}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
            finally:
                for task in (receiver, sender):
                    task.cancel()
                await asyncio.gather(receiver, sender, return_exceptions=True)
        finally:
            try:
                await ws.close()
            except Exception:
                pass

    def _options(self, uid: str) -> dict[str, Any]:
        options: dict[str, Any] = {
            "uid": uid,
            "language": self.language,
            "task": "transcribe",
            "model": self.config.model,
            "use_vad": True,
            "audio_format": "float32",
        }
        if self.hotwords:
            options["hotwords"] = self.hotwords
        if self._labeler is not None:
            options["enable_diarization"] = True
            if self.config.speaker_threshold is not None:
                options["diarization_threshold"] = self.config.speaker_threshold
            if self.max_speakers:
                options["max_speakers"] = self.max_speakers
        return options

    async def _send(self, ws: Any, uid: str, server_ready: asyncio.Event) -> None:
        await server_ready.wait()
        # Audio time starts with the first chunk sent on this connection, so
        # that is the wall-clock anchor for its segment offsets.
        chunk = await self._queue.get()
        self._mapper = SegmentMapper(uid, datetime.now(timezone.utc), self._labeler)
        self._mapper.language = self.language
        # Segment times are offsets into this connection's audio, so the
        # window restarts with it.
        self._window = AudioWindow() if self._tracker is not None else None
        while True:
            if self._window is not None:
                self._window.append(chunk)
            await ws.send(chunk)
            chunk = await self._queue.get()

    async def _receive(self, ws: Any, uid: str, server_ready: asyncio.Event) -> None:
        async for raw in ws:
            try:
                message = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(message, dict):
                continue
            if message.get("uid") not in (None, uid):
                continue

            if message.get("status") == "WAIT":
                raise InRoomRelayError(
                    "The transcription server is busy with other recordings. "
                    "Try again in a few minutes."
                )
            if message.get("status") == "ERROR":
                raise InRoomRelayError(
                    f"The transcription server reported an error: "
                    f"{message.get('message', 'unknown')}"
                )
            if message.get("message") == "SERVER_READY":
                server_ready.set()
                if self._ready is not None and not self._ready.done():
                    self._ready.set_result(None)
                else:
                    await self._on_status({"type": "transcriber", "status": "ready"})
                continue
            if message.get("message") == "DISCONNECT":
                # Outlived --max_connection_time; the caller reconnects.
                return

            mapper = self._mapper
            if mapper is None:
                continue
            if isinstance(message.get("language"), str):
                mapper.language = message["language"]
            segments = message.get("segments")
            if isinstance(segments, list):
                frame = mapper.map(segments)
                if frame is not None:
                    self._last_result_at = time.monotonic()
                    await self._label(mapper, frame[0])
                    await self._on_transcript(*frame)
                    if self._since_refine >= REFINE_EVERY_SEGMENTS:
                        await self._refine(mapper)

    async def _label(
        self, mapper: SegmentMapper, confirmed: list[dict[str, Any]]
    ) -> None:
        """Give newly completed segments their speaker (tracker mode only)."""
        tracker = self._tracker
        if tracker is None:
            return
        for seg in confirmed:
            segment_id = seg["segment_id"]
            known = self._labelled.get(segment_id)
            if known is not None:
                # Reworded: same audio, so the same speaker.
                seg["speaker"] = known["speaker"]
            else:
                seconds = max(0.0, seg["end_time"] - seg["start_time"])
                seg["speaker"] = tracker.add(
                    segment_id, await self._embed(seg), seconds
                )
                self._since_refine += 1
            mapper.assign_speaker(segment_id, seg["speaker"])
            self._labelled[segment_id] = dict(seg)

    async def _embed(self, seg: dict[str, Any]) -> list[float] | None:
        if self._window is None or self._embedder is None:
            return None
        pcm = self._window.slice(seg["start_time"], seg["end_time"])
        if len(pcm) < MIN_EMBED_SECONDS * SAMPLE_RATE * 4:
            return None
        return await self._embedder.embed(pcm)

    async def _refine(self, mapper: SegmentMapper | None) -> None:
        """Reconsider earlier labels and send out the ones that changed."""
        tracker = self._tracker
        if tracker is None:
            return
        self._since_refine = 0
        changes = tracker.refine()
        corrected: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        for segment_id, speaker in changes.items():
            known = self._labelled.get(segment_id)
            if known is None:
                continue
            known.update(speaker=speaker, updated_at=now)
            if mapper is not None:
                mapper.assign_speaker(segment_id, speaker)
            corrected.append(dict(known))
        if corrected and self._on_relabel is not None:
            try:
                await self._on_relabel(corrected)
            except Exception:
                logger.exception("Failed to store corrected in-room speakers")
