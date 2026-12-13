"""Stream one in-room recording to WhisperLiveKit and hand back its lines.

Protocol (checked against WhisperLiveKit 0.2.28 ``basic_server.py`` and
``docs/API.md``): the client opens ``/asr``, optionally with ``language`` and
``context`` query parameters. The server sends ``{"type": "config",
"useAudioWorklet": ...}``, true when it was started with ``--pcm-input`` and
so expects 16 kHz mono signed 16-bit PCM. It then answers audio with updates
carrying ``lines`` and the uncommitted buffers. An empty binary frame ends the
audio; the server finishes what it has, sends ``{"type": "ready_to_stop"}``
and closes.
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
from urllib.parse import urlencode

import numpy as np
import websockets

from dna.transcription_providers.transcription_provider_base import (
    AudioStream,
    AudioStreamError,
    RelabelCallback,
    StatusCallback,
    TranscriptCallback,
)
from dna.transcription_providers.whisperlivekit.lines import (
    LineMapper,
    SpeakerLabeler,
)

logger = logging.getLogger(__name__)

# 100 ms chunks, so about 30 s of audio held while the server is slow or
# reconnecting. Beyond that the oldest audio is dropped: capture must never be
# blocked by the transcriber.
MAX_QUEUED_CHUNKS = 300

# The first connection after a server restart may wait on model downloads.
READY_TIMEOUT_SECONDS = 180.0

RECONNECT_DELAYS_SECONDS = (0.5, 2.0, 5.0)

# A connection that lasted at least this long counts as healthy, so a later
# drop gets the full set of reconnect attempts again.
HEALTHY_CONNECTION_SECONDS = 30.0

# After Stop the server is told the audio has ended and given this long to
# send its last lines.
FINISH_TIMEOUT_SECONDS = 15.0

# The server rejects a longer ``context``.
MAX_CONTEXT_CHARS = 1000


def float32_to_s16le(chunk: bytes) -> bytes:
    """DNA's audio (little-endian float32) as the PCM WhisperLiveKit takes."""
    samples = np.frombuffer(chunk[: len(chunk) - len(chunk) % 4], dtype="<f4")
    return (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


@dataclass
class WhisperLiveKitConfig:
    # The server's /asr socket, as the backend reaches it.
    url: str = field(
        default_factory=lambda: os.getenv(
            "WHISPERLIVEKIT_URL", "ws://whisperlivekit:8000/asr"
        )
    )
    # Only for servers started with --api-token.
    api_token: str | None = field(
        default_factory=lambda: os.getenv("WHISPERLIVEKIT_API_TOKEN") or None
    )
    # Use the speakers the server reports. It only reports them when started
    # with --diarization; otherwise every line is its speaker 1.
    speaker_detection: bool = field(
        default_factory=lambda: os.getenv("DNA_IN_ROOM_SPEAKER_DETECTION", "")
        .strip()
        .lower()
        not in ("0", "false", "no", "off")
    )


class WhisperLiveKitStream(AudioStream):
    """Owns the WhisperLiveKit connection for one recording.

    ``feed`` never blocks. Audio is queued and a background task forwards it,
    reconnecting when the server drops the connection; lines already stored
    are kept and timestamps restart from the reconnect time.
    """

    def __init__(
        self,
        session_id: str,
        on_transcript: TranscriptCallback,
        on_status: StatusCallback,
        on_relabel: RelabelCallback | None = None,
        language: str | None = None,
        hotwords: str | None = None,
        config: WhisperLiveKitConfig | None = None,
        connect: Callable[..., Awaitable[Any]] | None = None,
    ) -> None:
        self.session_id = session_id
        self.language = language or None
        self.hotwords = hotwords or None
        self.config = config or WhisperLiveKitConfig()
        self.dropped_chunks = 0
        self._labeler = SpeakerLabeler() if self.config.speaker_detection else None
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_relabel = on_relabel
        self._connect = connect or websockets.connect
        # ``None`` marks the end of the audio.
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue(
            maxsize=MAX_QUEUED_CHUNKS
        )
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[None] | None = None
        self._stopping = False
        self._streaming = False
        self._mapper: LineMapper | None = None
        self._connections = 0
        # The in-progress text last sent on, so a frame that only revises
        # stored lines does not resend it.
        self._shown: list[tuple[str, str, str]] = []

    async def start(self) -> None:
        """Connect and wait until the server is ready for audio.

        Raises ``AudioStreamError`` if it cannot be reached or cannot be used.
        """
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run())
        try:
            await asyncio.wait_for(
                asyncio.shield(self._ready), timeout=READY_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            await self.stop()
            raise AudioStreamError(
                "The transcription server did not become ready in time."
            ) from None
        except AudioStreamError:
            await self.stop()
            raise

    def feed(self, chunk: bytes) -> None:
        """Queue a float32 PCM chunk, dropping the oldest if the queue is full."""
        if self._stopping:
            return
        self._put(chunk)

    def _put(self, item: bytes | None) -> None:
        if self._queue.full():
            self._queue.get_nowait()
            self.dropped_chunks += 1
        self._queue.put_nowait(item)

    async def stop(self) -> None:
        """End the recording, keeping what was said right up to this point.

        Audio already queued is still sent, then the server is told the audio
        has ended and given a moment to send its last lines.
        """
        if self._stopping:
            return
        self._stopping = True
        task = self._task
        if task is not None and not task.done():
            if self._streaming:
                self._put(None)
                await asyncio.wait({task}, timeout=FINISH_TIMEOUT_SECONDS)
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await self._flush()
        if self.dropped_chunks:
            logger.warning(
                "In-room session %s dropped %d audio chunk(s) while the "
                "transcriber was behind",
                self.session_id,
                self.dropped_chunks,
            )

    async def _flush(self) -> None:
        mapper, self._mapper = self._mapper, None
        if mapper is None:
            return
        promoted = mapper.flush()
        if promoted:
            try:
                await self._on_transcript(promoted, [])
            except Exception:
                logger.exception("Failed to store final in-room segments")

    def _fail_start(self, error: AudioStreamError) -> bool:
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
            except AudioStreamError as e:
                # The server said no; retrying at once will not change that.
                if not self._fail_start(e):
                    await self._on_status({"type": "error", "error": str(e)})
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(
                    "WhisperLiveKit connection for session %s failed: %s",
                    self.session_id,
                    e,
                )
                reason = "Could not reach the transcription server."

            await self._flush()
            if self._stopping:
                return
            # Never retry the very first connection: Start should fail fast
            # with a clear message when the server is not running.
            if self._fail_start(AudioStreamError(reason)):
                return
            if time.monotonic() - connected_at >= HEALTHY_CONNECTION_SECONDS:
                attempt = 0
            if attempt >= len(RECONNECT_DELAYS_SECONDS):
                await self._on_status({"type": "error", "error": reason})
                return
            await self._on_status({"type": "transcriber", "status": "reconnecting"})
            await asyncio.sleep(RECONNECT_DELAYS_SECONDS[attempt])
            attempt += 1

    def _url(self) -> str:
        params: dict[str, str] = {}
        if self.language:
            params["language"] = self.language
        if self.hotwords:
            # Glossary terms, as context for the transcriber. Cut at a term
            # boundary so the server's length limit never rejects the session.
            context = self.hotwords[:MAX_CONTEXT_CHARS]
            if len(self.hotwords) > MAX_CONTEXT_CHARS and "," in context:
                context = context.rsplit(",", 1)[0]
            params["context"] = context
        if not params:
            return self.config.url
        separator = "&" if "?" in self.config.url else "?"
        return f"{self.config.url}{separator}{urlencode(params)}"

    async def _run_connection(self) -> None:
        # Unique per connection: segment ids are namespaced by it, and line
        # times restart from zero on every reconnect.
        self._connections += 1
        uid = f"dna-{self.session_id}-{int(time.time() * 1000)}-{self._connections}"
        kwargs: dict[str, Any] = {"max_size": None}
        if self.config.api_token:
            kwargs["extra_headers"] = {
                "Authorization": f"Bearer {self.config.api_token}"
            }
        ws = await self._connect(self._url(), **kwargs)
        try:
            server_ready = asyncio.Event()
            receiver = asyncio.create_task(self._receive(ws, server_ready))
            sender = asyncio.create_task(self._send(ws, uid, server_ready))
            try:
                done, _ = await asyncio.wait(
                    {receiver, sender}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
            finally:
                self._streaming = False
                for task in (receiver, sender):
                    task.cancel()
                await asyncio.gather(receiver, sender, return_exceptions=True)
        finally:
            try:
                await ws.close()
            except Exception:
                pass

    async def _send(self, ws: Any, uid: str, server_ready: asyncio.Event) -> None:
        await server_ready.wait()
        while True:
            chunk = await self._queue.get()
            if chunk is None:
                await ws.send(b"")
                # The receiver ends the connection when the server is done.
                await asyncio.Event().wait()
            if self._mapper is None:
                # Audio time starts with the first chunk sent on this
                # connection, so that is the anchor for its line offsets.
                self._mapper = LineMapper(
                    uid, datetime.now(timezone.utc), self._labeler, self.language
                )
            await ws.send(float32_to_s16le(chunk))

    async def _receive(self, ws: Any, server_ready: asyncio.Event) -> None:
        async for raw in ws:
            try:
                message = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(message, dict):
                continue

            kind = message.get("type")
            if kind == "error" or message.get("status") == "error":
                raise AudioStreamError(
                    "The transcription server reported an error: "
                    f"{message.get('error') or 'unknown'}"
                )
            if kind == "config":
                if not message.get("useAudioWorklet"):
                    raise AudioStreamError(
                        "The WhisperLiveKit server must be started with "
                        "--pcm-input to transcribe in-room audio."
                    )
                server_ready.set()
                self._streaming = True
                if self._ready is not None and not self._ready.done():
                    self._ready.set_result(None)
                else:
                    await self._on_status({"type": "transcriber", "status": "ready"})
                continue
            if kind == "ready_to_stop":
                return
            if kind is not None:
                continue

            mapper = self._mapper
            if mapper is None:
                continue
            frame = mapper.map(message)
            if frame is None:
                continue
            confirmed, revised, pending = frame
            if revised and self._on_relabel is not None:
                # Back to wherever each line was first stored.
                try:
                    await self._on_relabel(revised)
                except Exception:
                    logger.exception("Failed to store revised in-room lines")
            shown = [
                (seg["segment_id"], seg["text"], seg["speaker"]) for seg in pending
            ]
            if confirmed or shown != self._shown:
                self._shown = shown
                await self._on_transcript(confirmed, pending)
