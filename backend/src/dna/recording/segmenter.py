"""Cutting a stopped recording into one clip per visit to a version.

The same for every source: by the time a recording gets here it is media
files on disk and a log of in-review changes, however they arrived.
"""

import logging
import os
from pathlib import Path
from typing import Optional

from dna.models.recording_session import (
    RecordingPart,
    RecordingSegment,
    RecordingSession,
    RecordingState,
    TrackKind,
)
from dna.recording import ffmpeg, live_audio
from dna.recording.clock import as_utc
from dna.recording.paths import clip_filename, clip_name
from dna.recording.service import (
    RecordingConflictError,
    can_transition,
    publish_status,
)
from dna.recording.spans import DEFAULT_MIN_SPAN_SECONDS, Span, compute_spans
from dna.storage_providers.storage_provider_base import StorageProviderBase

logger = logging.getLogger(__name__)

# How long after a span begins its media may start and still be cut. Covers
# the gap between a sender announcing a recording and its first frame.
MEDIA_LEAD_TOLERANCE_SECONDS = 2.0


class SegmentError(Exception):
    """The recording cannot be cut; the message is safe to show a user."""


def min_span_seconds() -> float:
    """Shortest visit that gets a clip, from ``DNA_RECORDING_MIN_CLIP_SECONDS``."""
    raw = os.getenv("DNA_RECORDING_MIN_CLIP_SECONDS", "")
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_MIN_SPAN_SECONDS
    return value if value >= 0 else DEFAULT_MIN_SPAN_SECONDS


async def _video_parts(recording: RecordingSession) -> list[RecordingPart]:
    """The recording's video files in timeline order, each with a duration."""
    video_tracks = {t.id for t in recording.tracks if t.kind == TrackKind.VIDEO}
    parts = sorted(
        (p for p in recording.parts if video_tracks.intersection(p.track_ids)),
        key=lambda p: p.start,
    )
    if not parts:
        raise SegmentError("The recording has no video to cut")
    measured = []
    for part in parts:
        if part.duration is None:
            info = await ffmpeg.probe(Path(part.path))
            part = part.model_copy(update={"duration": info.duration})
        measured.append(part)
    return measured


def _live_audio_part(recording: RecordingSession) -> Optional[RecordingPart]:
    """The recording's sound kept from the session's live audio, if any."""
    for part in recording.parts:
        if part.index == live_audio.LIVE_AUDIO_PART_INDEX:
            return part
    return None


async def _keep_live_audio(
    storage: StorageProviderBase, recording: RecordingSession
) -> RecordingSession:
    """Move the live audio into the recording's folder, encoded.

    It was written as raw samples outside the folder, which did not exist
    yet. Kept beside the video as the full sound of the recording. If it
    cannot be encoded the recording is cut without sound rather than not
    cut at all.
    """
    part = _live_audio_part(recording)
    if part is None or not recording.folder:
        return recording
    source = Path(part.path)
    if source.suffix != live_audio.RAW_SUFFIX:
        return recording  # already done, on an earlier cut
    dest = Path(recording.folder) / f"recording_{recording.id}_audio.m4a"
    try:
        await ffmpeg.encode_raw_audio(source, live_audio.SAMPLE_RATE, dest)
    except (ffmpeg.FfmpegError, OSError) as e:
        logger.warning(
            "Recording %s will be cut without its live audio: %s", recording.id, e
        )
        parts = [p for p in recording.parts if p is not part]
    else:
        source.unlink(missing_ok=True)
        kept = part.model_copy(update={"path": str(dest)})
        parts = [kept if p is part else p for p in recording.parts]
    updated = await storage.update_recording_session(
        recording.id, {"parts": [p.model_dump() for p in parts]}
    )
    return updated or recording.model_copy(update={"parts": parts})


def _part_for(span: Span, parts: list[RecordingPart]) -> tuple[RecordingPart, float]:
    """The file a span is cut from, and where in the recording the cut starts.

    That is the span's own start, except when the media begins a moment after
    it: a sender says a recording has started before its first frame exists,
    so the version in review at the start is always slightly ahead of the
    video. Such a span starts with the media instead.
    """
    for part in parts:
        start = span.start
        if 0 < part.start - start <= MEDIA_LEAD_TOLERANCE_SECONDS:
            start = part.start
        if part.start <= start < part.start + part.duration:
            if span.end > part.start + part.duration + 0.001:
                raise SegmentError(
                    "A clip would run across two media files, which is not "
                    "supported yet"
                )
            return part, start
    raise SegmentError("Part of the recording has no media")


async def _cut_all(
    recording: RecordingSession, version_labels: dict[str, str]
) -> list[RecordingSegment]:
    if not recording.folder:
        raise SegmentError("The recording has no media to cut")
    parts = await _video_parts(recording)
    media_end = max(p.start + p.duration for p in parts)
    duration = (
        media_end if recording.duration is None else min(recording.duration, media_end)
    )
    started = as_utc(recording.t0)
    folder = Path(recording.folder)
    sound = _live_audio_part(recording)

    segments = []
    for span in compute_spans(recording.events, duration, min_span_seconds()):
        part, start = _part_for(span, parts)
        label = version_labels.get(span.version_id) or f"version-{span.version_id}"
        dest = folder / clip_filename(label, started, span.clip_index)
        from_live_audio = (
            {"audio": Path(sound.path), "audio_start": start - sound.start}
            if sound
            else {}
        )
        await ffmpeg.cut(
            Path(part.path),
            start - part.start,
            span.end - start,
            dest,
            **from_live_audio,
        )
        segments.append(
            RecordingSegment(
                playlist_id=span.playlist_id,
                version_id=span.version_id,
                clip_index=span.clip_index,
                start=start,
                end=span.end,
                name=clip_name(label, started, span.clip_index),
                path=str(dest),
            )
        )
    return segments


async def segment_recording(
    storage: StorageProviderBase,
    recording: RecordingSession,
    version_labels: Optional[dict[str, str]] = None,
) -> RecordingSession:
    """Cut a recording into clips and leave it ``ready`` or ``failed``.

    ``version_labels`` maps version IDs to the names used in clip file names
    (a version's code); a version without one is named after its ID.

    A recording that cannot be cut is marked ``failed`` with the reason, and
    can be cut again once the cause is fixed. Raises
    ``RecordingConflictError`` only when the recording is in no state to be
    cut at all.
    """
    if not can_transition(recording.state, RecordingState.SEGMENTING):
        raise RecordingConflictError(
            f"A recording that is {recording.state.value} cannot be cut"
        )
    started = await storage.update_recording_session(
        recording.id, {"state": RecordingState.SEGMENTING.value, "error": None}
    )
    if started is None:
        raise LookupError("Recording not found")
    await publish_status(started)

    try:
        started = await _keep_live_audio(storage, started)
        segments = await _cut_all(started, version_labels or {})
        fields: dict = {
            "state": RecordingState.READY.value,
            "segments": [segment.model_dump() for segment in segments],
        }
    except (SegmentError, ffmpeg.FfmpegError) as e:
        logger.warning("Recording %s could not be cut: %s", recording.id, e)
        fields = {"state": RecordingState.FAILED.value, "error": str(e)}
    except Exception:
        logger.exception("Recording %s could not be cut", recording.id)
        fields = {
            "state": RecordingState.FAILED.value,
            "error": "The recording could not be cut into clips.",
        }

    finished = await storage.update_recording_session(recording.id, fields)
    if finished is None:
        raise LookupError("Recording not found")
    await publish_status(finished)
    return finished
