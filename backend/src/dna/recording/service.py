"""Recording session lifecycle.

Everything here is common to every source of a recording. State lives in
storage rather than in this process, so a recording survives a backend
restart: the sender keeps capturing and carries on posting to it.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from dna.events import EventType, get_event_publisher
from dna.models.recording_session import (
    CLIENT_CLOCK,
    SERVER_CLOCK,
    ClockAnchor,
    ClockMapping,
    CreateRecordingSessionRequest,
    InReviewEvent,
    RecordingSession,
    RecordingState,
    RecordingTrack,
)
from dna.models.session import Session
from dna.recording import live_audio
from dna.recording.clock import epoch_seconds, to_session_time
from dna.storage_providers.storage_provider_base import StorageProviderBase

logger = logging.getLogger(__name__)

# The states a recording may move to from each state.
_TRANSITIONS: dict[RecordingState, set[RecordingState]] = {
    RecordingState.RECORDING: {RecordingState.AWAITING_MEDIA, RecordingState.FAILED},
    RecordingState.AWAITING_MEDIA: {RecordingState.SEGMENTING, RecordingState.FAILED},
    RecordingState.SEGMENTING: {RecordingState.READY, RecordingState.FAILED},
    RecordingState.READY: set(),
    # A failed cut can be tried again once whatever broke it is fixed.
    RecordingState.FAILED: {RecordingState.SEGMENTING},
}


class RecordingConflictError(Exception):
    """The request does not fit the recording's current state."""


def can_transition(current: RecordingState, target: RecordingState) -> bool:
    return target in _TRANSITIONS[current]


def _timed(
    recording: RecordingSession,
    occurred_at: Optional[datetime],
    received_at: datetime,
) -> tuple[str, float, float]:
    """Place an instant on the recording's timeline.

    Returns the clock it was timed on, the time on that clock and the session
    time. The sender's own time is used when it gave one and the recording has
    its clock; otherwise the time DNA received it. Session time never goes
    below zero: a change reported from just before the start belongs to the
    start.
    """
    if occurred_at is not None and CLIENT_CLOCK in recording.clocks:
        clock, source_time = CLIENT_CLOCK, epoch_seconds(occurred_at)
    else:
        clock, source_time = SERVER_CLOCK, epoch_seconds(received_at)
    session_time = to_session_time(recording.clocks[clock], source_time)
    return clock, source_time, max(session_time, 0.0)


async def publish_status(recording: RecordingSession) -> None:
    await get_event_publisher().publish(
        EventType.RECORDING_STATUS_CHANGED,
        {
            "recording_id": recording.id,
            "session_id": recording.session_id,
            "state": recording.state.value,
            "error": recording.error,
        },
    )


async def start_recording(
    storage: StorageProviderBase,
    dna_session: Session,
    request: CreateRecordingSessionRequest,
    started_by: str,
) -> RecordingSession:
    """Start a recording on a DNA session.

    The version already in review is logged as the first event, so the
    opening stretch of the recording belongs to it. Raises
    ``RecordingConflictError`` if the session is already being recorded.
    """
    active = await storage.get_recording_sessions_for_session(
        dna_session.id, states=[RecordingState.RECORDING.value]
    )
    if active:
        raise RecordingConflictError("This session is already being recorded")

    t0 = datetime.now(timezone.utc)
    clocks = {
        SERVER_CLOCK: ClockMapping(
            anchors=[ClockAnchor(source_time=epoch_seconds(t0), session_time=0.0)]
        )
    }
    if request.client_started_at is not None:
        clocks[CLIENT_CLOCK] = ClockMapping(
            anchors=[
                ClockAnchor(
                    source_time=epoch_seconds(request.client_started_at),
                    session_time=0.0,
                )
            ]
        )
    track_clock = CLIENT_CLOCK if CLIENT_CLOCK in clocks else SERVER_CLOCK

    events: list[InReviewEvent] = []
    if dna_session.in_review_version_id:
        events.append(
            InReviewEvent(
                session_time=0.0,
                playlist_id=dna_session.in_review_playlist_id,
                version_id=dna_session.in_review_version_id,
                clock=SERVER_CLOCK,
                source_time=epoch_seconds(t0),
                received_at=t0,
            )
        )

    tracks = [
        RecordingTrack(id=track.id, kind=track.kind, role=track.role, clock=track_clock)
        for track in request.tracks
    ]
    if request.live_audio:
        tracks.append(live_audio.live_audio_track())

    recording = await storage.create_recording_session(
        {
            "session_id": dna_session.id,
            "source": request.source,
            "state": RecordingState.RECORDING.value,
            "t0": t0,
            "started_by": started_by,
            "clocks": {name: clock.model_dump() for name, clock in clocks.items()},
            "tracks": [track.model_dump(mode="json") for track in tracks],
            "parts": [],
            "events": [event.model_dump() for event in events],
        }
    )
    if request.live_audio:
        live_audio.open_capture(recording)
    await publish_status(recording)
    return recording


async def stop_recording(
    storage: StorageProviderBase,
    recording: RecordingSession,
    occurred_at: Optional[datetime] = None,
) -> RecordingSession:
    """Stop a recording; it then waits for its media.

    Raises ``RecordingConflictError`` if it is not recording.
    """
    if not can_transition(recording.state, RecordingState.AWAITING_MEDIA):
        raise RecordingConflictError("This recording has already been stopped")

    _, _, duration = _timed(recording, occurred_at, datetime.now(timezone.utc))
    updated = await storage.update_recording_session(
        recording.id,
        {"state": RecordingState.AWAITING_MEDIA.value, "duration": duration},
    )
    if updated is None:
        raise LookupError("Recording not found")
    updated = await live_audio.finish_capture(storage, updated)
    await publish_status(updated)
    return updated


async def log_in_review_change(
    storage: StorageProviderBase,
    dna_session: Session,
    occurred_at: Optional[datetime] = None,
) -> None:
    """Log the session's in-review version to its active recordings.

    Called after an in-review update is accepted. Nothing is logged when the
    version in review is the one the recording last saw, which is what a pin
    change or a repeated request looks like.

    Never raises: failing to log must not fail the in-review update itself.
    """
    try:
        recordings = await storage.get_recording_sessions_for_session(
            dna_session.id, states=[RecordingState.RECORDING.value]
        )
        received_at = datetime.now(timezone.utc)
        for recording in recordings:
            last = recording.events[-1] if recording.events else None
            current = (
                dna_session.in_review_playlist_id,
                dna_session.in_review_version_id,
            )
            seen = (last.playlist_id, last.version_id) if last else (None, None)
            if seen == current:
                continue
            clock, source_time, session_time = _timed(
                recording, occurred_at, received_at
            )
            await storage.append_recording_event(
                recording.id,
                InReviewEvent(
                    session_time=session_time,
                    playlist_id=current[0],
                    version_id=current[1],
                    clock=clock,
                    source_time=source_time,
                    received_at=received_at,
                ).model_dump(),
            )
    except Exception:
        logger.exception(
            "Could not log the in-review change to recordings of session %s",
            dna_session.id,
        )
