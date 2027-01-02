"""Thumbnails of recording clips.

A thumbnail is the middle frame of a clip, kept beside it as a JPEG. It is
made the first time it is asked for, so clips cut before thumbnails existed
get one too.
"""

from pathlib import Path

from dna.models.recording_session import RecordingSegment, RecordingSession
from dna.recording import ffmpeg


class ClipNotFoundError(Exception):
    """The recording has no such clip, or the clip's file is gone."""


def find_clip(
    recording: RecordingSession, version_id: str, clip_index: int
) -> RecordingSegment:
    for segment in recording.segments:
        if segment.version_id == version_id and segment.clip_index == clip_index:
            return segment
    raise ClipNotFoundError("Clip not found")


def thumbnail_path(segment: RecordingSegment) -> Path:
    return Path(segment.path).with_suffix(".jpg")


async def clip_thumbnail(
    recording: RecordingSession, version_id: str, clip_index: int
) -> Path:
    """Path of a clip's thumbnail, making it if it does not exist yet.

    Raises ``ClipNotFoundError`` for an unknown clip or a missing clip file,
    and ``ffmpeg.FfmpegError`` if the frame cannot be read.
    """
    segment = find_clip(recording, version_id, clip_index)
    dest = thumbnail_path(segment)
    if dest.is_file():
        return dest
    clip = Path(segment.path)
    if not clip.is_file():
        raise ClipNotFoundError("The clip's file is missing")
    await ffmpeg.thumbnail(clip, (segment.end - segment.start) / 2, dest)
    return dest
