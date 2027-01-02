"""Receiving a recording from a sender: its media and its in-review changes.

Whatever sends them, they end up the same way: files in the recording's
folder and events in its log. Once a stopped recording has all its media it
is cut into clips.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dna.models.recording_session import (
    CLIENT_CLOCK,
    SERVER_CLOCK,
    InReviewEvent,
    RecordedInReviewChange,
    RecordingPart,
    RecordingSession,
    RecordingState,
)
from dna.models.session import Session
from dna.recording import ffmpeg
from dna.recording.clock import as_utc, epoch_seconds, to_session_time
from dna.recording.paths import recording_root, safe_name, session_folder
from dna.recording.segmenter import segment_recording
from dna.recording.service import RecordingConflictError
from dna.storage_providers.storage_provider_base import StorageProviderBase

logger = logging.getLogger(__name__)

# Container formats a sender may upload, by file extension.
MEDIA_EXTENSIONS = frozenset({"mp4", "mov", "mkv", "webm", "m4a", "wav"})
DEFAULT_MEDIA_EXTENSION = "mp4"

# States in which a recording still takes media and events.
_OPEN_STATES = (RecordingState.RECORDING, RecordingState.AWAITING_MEDIA)


class MediaRejectedError(Exception):
    """An upload is not usable media; the message is safe to show."""


def _require_open(recording: RecordingSession, what: str) -> None:
    if recording.state not in _OPEN_STATES:
        raise RecordingConflictError(
            f"A recording that is {recording.state.value} no longer takes {what}"
        )


def media_extension(filename: Optional[str]) -> str:
    """Extension to store an upload under, from the sender's file name."""
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    return suffix if suffix in MEDIA_EXTENSIONS else DEFAULT_MEDIA_EXTENSION


def _part_filename(
    session_label: str, recording: RecordingSession, index: int, whole: bool, ext: str
) -> str:
    """Name of a media file within the recording's folder.

    The time of day keeps a second recording of the same session on the same
    day from replacing the first.
    """
    started = as_utc(recording.t0)
    stem = f"{safe_name(session_label)}_{started:%Y-%m-%d_%H%M%S}"
    if whole:
        return f"{stem}_full.{ext}"
    return f"{stem}_part{index:03d}.{ext}"


async def _write(stream: AsyncIterator[bytes], dest: Path) -> int:
    """Write ``stream`` to ``dest``; returns the number of bytes written.

    Written under a temporary name and moved into place, so an upload cut
    short never leaves a file that looks complete.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{dest.name}.partial")
    size = 0
    try:
        with partial.open("wb") as out:
            async for chunk in stream:
                size += len(chunk)
                # Off the event loop: a slow disk must not stall the server.
                await asyncio.to_thread(out.write, chunk)
        if size:
            os.replace(partial, dest)
    finally:
        partial.unlink(missing_ok=True)
    return size


async def store_media(
    storage: StorageProviderBase,
    recording: RecordingSession,
    dna_session: Session,
    project_label: str,
    stream: AsyncIterator[bytes],
    *,
    root: Optional[Path] = None,
    index: int = 0,
    start: float = 0.0,
    final: bool = True,
    track_ids: Optional[list[str]] = None,
    filename: Optional[str] = None,
) -> RecordingSession:
    """Store one media file of a recording.

    ``index`` identifies the file: sending the same index again replaces it,
    so a failed upload can simply be retried. ``root`` is the folder the
    recording's own folder is made in (the deployment's by default); it only
    matters for the first file. ``start`` is the session time
    of its first frame. ``final`` says no more media will follow. With no
    ``track_ids`` the file is taken to carry every track of the recording.

    Raises ``RecordingConflictError`` if the recording no longer takes media,
    ``ValueError`` for an unknown track and ``MediaRejectedError`` if the file
    is empty or not media.
    """
    _require_open(recording, "media")
    known = [track.id for track in recording.tracks]
    carried = list(track_ids) if track_ids else known
    unknown = sorted(set(carried) - set(known))
    if unknown:
        raise ValueError(f"Unknown track: {', '.join(unknown)}")

    session_label = dna_session.name or dna_session.id
    folder = (
        Path(recording.folder)
        if recording.folder
        else session_folder(
            root or recording_root(),
            project_label,
            session_label,
            as_utc(recording.t0).date(),
        )
    )
    whole = final and index == 0
    dest = folder / _part_filename(
        session_label, recording, index, whole, media_extension(filename)
    )

    if not await _write(stream, dest):
        raise MediaRejectedError("The upload was empty")

    duration: Optional[float] = None
    try:
        duration = (await ffmpeg.probe(dest)).duration
    except ffmpeg.FfmpegError as e:
        # Without ffmpeg the file cannot be checked here; cutting will say so.
        if ffmpeg.ffmpeg_available():
            dest.unlink(missing_ok=True)
            raise MediaRejectedError(
                "The upload is not a media file DNA can read"
            ) from e

    part = RecordingPart(
        index=index, path=str(dest), track_ids=carried, start=start, duration=duration
    )
    parts = [p for p in recording.parts if p.index != index] + [part]
    parts.sort(key=lambda p: p.index)
    fields: dict[str, Any] = {
        "folder": str(folder),
        "parts": [p.model_dump() for p in parts],
    }
    if final:
        fields["media_complete"] = True
    updated = await storage.update_recording_session(recording.id, fields)
    if updated is None:
        raise LookupError("Recording not found")
    return updated


async def log_recorded_changes(
    storage: StorageProviderBase,
    recording: RecordingSession,
    changes: list[RecordedInReviewChange],
) -> RecordingSession:
    """Add in-review changes that happened earlier to a recording's log.

    For a sender that could not report them live. Only the log changes: the
    session's current in-review version is left alone. Each change is timed
    on the sender's clock when the recording has it, otherwise its time is
    read as DNA's own.
    """
    _require_open(recording, "events")
    clock = CLIENT_CLOCK if CLIENT_CLOCK in recording.clocks else SERVER_CLOCK
    received_at = datetime.now(timezone.utc)
    updated: Optional[RecordingSession] = recording
    for change in changes:
        source_time = epoch_seconds(change.occurred_at)
        cleared = change.version_id is None
        updated = await storage.append_recording_event(
            recording.id,
            InReviewEvent(
                session_time=max(
                    to_session_time(recording.clocks[clock], source_time), 0.0
                ),
                playlist_id=None if cleared else change.playlist_id,
                version_id=change.version_id,
                clock=clock,
                source_time=source_time,
                received_at=received_at,
            ).model_dump(),
        )
        if updated is None:
            raise LookupError("Recording not found")
    return updated


def ready_to_cut(recording: RecordingSession) -> bool:
    """Whether a recording is stopped and has all of its media."""
    return recording.state == RecordingState.AWAITING_MEDIA and recording.media_complete


def _version_label(prodtrack: Any, version_id: str) -> Optional[str]:
    try:
        version = prodtrack.get_entity("version", version_id, resolve_links=False)
    except Exception:
        logger.warning("Could not look up the name of version %s", version_id)
        return None
    return getattr(version, "name", None)


def can_retry_cut(recording: RecordingSession) -> bool:
    """Whether a recording failed with media in hand, so cutting can be retried."""
    return recording.state == RecordingState.FAILED and bool(recording.parts)


async def cut_when_ready(
    storage: StorageProviderBase, prodtrack: Any, recording_id: str
) -> None:
    """Cut a recording into clips if it is stopped and has all its media.

    Also cuts a recording whose earlier cut failed. Meant to run in the
    background after an upload, a stop or a retry: whichever comes last
    finds the recording ready. Never raises.
    """
    try:
        recording = await storage.get_recording_session(recording_id)
        if recording is None or not (
            ready_to_cut(recording) or can_retry_cut(recording)
        ):
            return
        version_ids = sorted({e.version_id for e in recording.events if e.version_id})
        labels: dict[str, str] = {}
        for version_id in version_ids:
            # The tracking client is synchronous.
            label = await asyncio.to_thread(_version_label, prodtrack, version_id)
            if label:
                labels[version_id] = label
        await segment_recording(storage, recording, labels)
    except RecordingConflictError:
        # Another request got there first.
        pass
    except Exception:
        logger.exception("Could not cut recording %s", recording_id)
