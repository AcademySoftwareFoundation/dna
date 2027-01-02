"""Starting and stopping a recording from DNA.

The recording itself is made by a sender such as the RV package, on the
machine driving the review. A sender that agrees to be controlled holds a
WebSocket open to DNA for its session and is that session's *recorder*. DNA
passes a start or stop request down the socket and waits for the answer, so
whoever is taking notes can run the recording without touching the review
machine.

A session has one recorder: the sender that connected last. The registry is
in this process's memory, like the ``/ws`` event clients.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Protocol

from dna.events import EventType, get_event_publisher
from dna.models.recording_session import RecorderStatus

logger = logging.getLogger(__name__)

# How long the recorder has to answer. Starting can wait on a microphone and
# on the transcription server loading its model.
START_TIMEOUT_SECONDS = 45.0
STOP_TIMEOUT_SECONDS = 15.0

ACTIONS = ("start", "stop")
PHASES = ("idle", "starting", "recording", "saving", "uploading")


class NoRecorderError(Exception):
    """No sender is connected to record the session."""


class RecorderRefusedError(Exception):
    """The recorder answered that it could not do what was asked."""


class RecorderTimeoutError(Exception):
    """The recorder did not answer in time."""


class RecorderSocket(Protocol):
    async def send_json(self, data: Any) -> None: ...

    async def close(self, code: int = 1000, reason: Optional[str] = None) -> None: ...


@dataclass(eq=False)
class Recorder:
    """A sender connected to record one session."""

    session_id: str
    socket: RecorderSocket
    user: str
    source: Optional[str] = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    # What the recorder last said it was doing.
    phase: Optional[str] = None
    progress: Optional[int] = None
    microphone: Optional[str] = None
    # Recording was paused from DNA: stopped, to be started again.
    paused: bool = False


def status_of(recorder: Optional[Recorder]) -> RecorderStatus:
    if recorder is None:
        return RecorderStatus(connected=False)
    return RecorderStatus(
        connected=True,
        user=recorder.user,
        source=recorder.source,
        connected_at=recorder.connected_at,
        paused=recorder.paused,
        phase=recorder.phase,
        progress=recorder.progress,
        microphone=recorder.microphone,
    )


async def _publish(session_id: str, recorder: Optional[Recorder]) -> None:
    status = status_of(recorder)
    await get_event_publisher().publish(
        EventType.RECORDING_RECORDER_CHANGED,
        {"session_id": session_id, **status.model_dump(mode="json")},
    )


class RecorderRegistry:
    """The recorder connected to each session, if any."""

    def __init__(self) -> None:
        self._recorders: dict[str, Recorder] = {}

    def get(self, session_id: str) -> Optional[Recorder]:
        return self._recorders.get(session_id)

    async def connect(
        self,
        session_id: str,
        socket: RecorderSocket,
        user: str,
        source: Optional[str] = None,
    ) -> Recorder:
        """Make ``socket`` the session's recorder, replacing an earlier one."""
        earlier = self._recorders.get(session_id)
        recorder = Recorder(session_id, socket, user, source)
        self._recorders[session_id] = recorder
        if earlier is not None:
            self._fail_pending(earlier, "The recorder was replaced by another.")
            try:
                await earlier.socket.send_json({"type": "replaced"})
                await earlier.socket.close(code=1000)
            except Exception:
                pass
        await _publish(session_id, recorder)
        return recorder

    async def disconnect(self, recorder: Recorder) -> None:
        """Forget ``recorder``. A recorder that was replaced is already gone."""
        self._fail_pending(recorder, "The recorder disconnected.")
        if self._recorders.get(recorder.session_id) is recorder:
            del self._recorders[recorder.session_id]
            await _publish(recorder.session_id, None)

    async def update_status(self, recorder: Recorder, message: dict[str, Any]) -> None:
        """Take what the recorder says it is doing, and pass it on if it changed."""
        phase = message.get("phase")
        phase = phase if phase in PHASES else None
        progress = message.get("progress")
        if isinstance(progress, bool) or not isinstance(progress, int):
            progress = None
        else:
            progress = max(0, min(100, progress))
        microphone = message.get("microphone")
        microphone = (
            microphone.strip()[:200]
            if isinstance(microphone, str) and microphone.strip()
            else None
        )
        # Recording again, however it was started, is no longer paused.
        paused = recorder.paused and phase not in ("starting", "recording")
        new = (phase, progress, microphone, paused)
        old = (recorder.phase, recorder.progress, recorder.microphone, recorder.paused)
        if new == old:
            return
        recorder.phase, recorder.progress, recorder.microphone, recorder.paused = new
        if self._recorders.get(recorder.session_id) is recorder:
            await _publish(recorder.session_id, recorder)

    async def pause(self, session_id: str, requested_by: str) -> None:
        """Stop the recording under way, to be resumed as a new one."""
        await self.request(session_id, "stop", requested_by, reason="pause")
        await self._set_paused(session_id, True)

    async def resume(
        self, session_id: str, requested_by: str, audio: Optional[str] = None
    ) -> None:
        """Start recording again after a pause."""
        await self.request(
            session_id, "start", requested_by, reason="resume", audio=audio
        )
        await self._set_paused(session_id, False)

    async def start(
        self, session_id: str, requested_by: str, audio: Optional[str] = None
    ) -> None:
        """Start recording. ``audio`` says where its sound comes from."""
        await self.request(session_id, "start", requested_by, audio=audio)
        await self._set_paused(session_id, False)

    async def stop(self, session_id: str, requested_by: str) -> None:
        """Stop recording. While paused nothing is recording: the pause ends."""
        recorder = self._recorders.get(session_id)
        if recorder is not None and recorder.paused:
            await self._set_paused(session_id, False)
            return
        await self.request(session_id, "stop", requested_by)

    async def _set_paused(self, session_id: str, paused: bool) -> None:
        recorder = self._recorders.get(session_id)
        if recorder is None or recorder.paused == paused:
            return
        recorder.paused = paused
        await _publish(session_id, recorder)

    async def request(
        self,
        session_id: str,
        action: str,
        requested_by: str,
        timeout: Optional[float] = None,
        reason: Optional[str] = None,
        audio: Optional[str] = None,
    ) -> None:
        """Ask the session's recorder to start or stop, and wait for its answer.

        ``reason`` tells the recorder why (``pause`` or ``resume``), for what
        it shows its own user. ``audio`` goes with a start: ``live`` when the
        recorder is to leave its microphone alone. Raises ``NoRecorderError``,
        ``RecorderRefusedError`` (with the recorder's reason) or
        ``RecorderTimeoutError``.
        """
        if action not in ACTIONS:
            raise ValueError(f"Unknown recorder action: {action}")
        recorder = self._recorders.get(session_id)
        if recorder is None:
            raise NoRecorderError("No recorder is connected to this session.")
        if timeout is None:
            timeout = (
                START_TIMEOUT_SECONDS if action == "start" else STOP_TIMEOUT_SECONDS
            )
        request_id = uuid.uuid4().hex
        answer: asyncio.Future = asyncio.get_running_loop().create_future()
        recorder.pending[request_id] = answer
        try:
            try:
                message = {
                    "type": action,
                    "request_id": request_id,
                    "requested_by": requested_by,
                }
                if reason:
                    message["reason"] = reason
                if audio:
                    message["audio"] = audio
                await recorder.socket.send_json(message)
            except Exception as e:
                raise NoRecorderError("The recorder is no longer connected.") from e
            try:
                error = await asyncio.wait_for(answer, timeout)
            except asyncio.TimeoutError as e:
                raise RecorderTimeoutError(
                    "The recorder did not answer in time."
                ) from e
        finally:
            recorder.pending.pop(request_id, None)
        if error is not None:
            raise RecorderRefusedError(error)

    def resolve(self, recorder: Recorder, message: dict[str, Any]) -> None:
        """Take the recorder's answer to a request. Unknown answers are ignored."""
        answer = recorder.pending.get(str(message.get("request_id")))
        if answer is None or answer.done():
            return
        if message.get("ok") is True:
            answer.set_result(None)
            return
        error = message.get("error")
        answer.set_result(
            error.strip()[:500]
            if isinstance(error, str) and error.strip()
            else "The recorder could not do that."
        )

    @staticmethod
    def _fail_pending(recorder: Recorder, reason: str) -> None:
        for answer in recorder.pending.values():
            if not answer.done():
                answer.set_result(reason)


_registry: Optional[RecorderRegistry] = None


def get_recorder_registry() -> RecorderRegistry:
    global _registry
    if _registry is None:
        _registry = RecorderRegistry()
    return _registry


def reset_recorder_registry() -> None:
    global _registry
    _registry = None
