"""Running ffmpeg and ffprobe.

ffmpeg is a system dependency of recording only. DNA runs without it;
cutting a recording then fails with a message saying what is missing.
"""

import asyncio
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

FFMPEG_MISSING = (
    "ffmpeg was not found. Install ffmpeg (with ffprobe) on the machine "
    "running the DNA backend to cut recordings into clips."
)

# How much of a failed command's output is kept for the error message.
_ERROR_TAIL_CHARS = 600


class FfmpegError(Exception):
    """ffmpeg or ffprobe is missing or failed; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class MediaInfo:
    duration: float
    has_video: bool
    has_audio: bool


def ffmpeg_available() -> bool:
    """Whether both ffmpeg and ffprobe are on the PATH."""
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


async def _run(*command: str) -> bytes:
    if not ffmpeg_available():
        raise FfmpegError(FFMPEG_MISSING)
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        tail = stderr.decode("utf-8", "replace").strip()[-_ERROR_TAIL_CHARS:]
        raise FfmpegError(f"{command[0]} failed: {tail}")
    return stdout


async def probe(path: Path) -> MediaInfo:
    """Length of a media file and which kinds of stream it has."""
    out = await _run(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type",
        "-of",
        "json",
        str(path),
    )
    try:
        data = json.loads(out)
        kinds = {stream.get("codec_type") for stream in data.get("streams", [])}
        return MediaInfo(
            duration=float(data["format"]["duration"]),
            has_video="video" in kinds,
            has_audio="audio" in kinds,
        )
    except (KeyError, TypeError, ValueError) as e:
        raise FfmpegError(f"Could not read media information from {path.name}") from e


def cut_command(source: Path, start: float, duration: float, dest: Path) -> list[str]:
    """The ffmpeg command that cuts one clip.

    The clip is re-encoded, so it starts and ends on the exact frames asked
    for rather than on the nearest keyframes. H.264 with yuv420p and the
    index up front is what production tracking players expect; audio is kept
    when the source has it.
    """
    return [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        # yuv420p needs even dimensions; a captured window may not have them.
        "-vf",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(dest),
    ]


async def cut(source: Path, start: float, duration: float, dest: Path) -> None:
    """Cut ``duration`` seconds of ``source`` from ``start`` into ``dest``.

    Written under a temporary name and moved into place, so a clip that
    exists is always a complete one.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{dest.name}.partial")
    try:
        await _run(*cut_command(source, start, duration, partial))
        os.replace(partial, dest)
    finally:
        partial.unlink(missing_ok=True)


# Wide enough to recognise a shot in a list; small enough to send many.
THUMBNAIL_WIDTH = 320


def thumbnail_command(source: Path, at: float, dest: Path) -> list[str]:
    """The ffmpeg command that saves the frame ``at`` seconds in as a JPEG."""
    return [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{at:.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        f"scale={THUMBNAIL_WIDTH}:-2",
        "-c:v",
        "mjpeg",
        "-q:v",
        "4",
        "-update",
        "1",
        "-f",
        "image2",
        str(dest),
    ]


async def thumbnail(source: Path, at: float, dest: Path) -> None:
    """Save the frame ``at`` seconds into ``source`` as a JPEG at ``dest``.

    Written under a temporary name and moved into place, like a clip. Fails
    if ffmpeg writes nothing, which it does without complaint when ``at`` is
    past the end of the video.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{dest.name}.partial")
    try:
        await _run(*thumbnail_command(source, at, partial))
        if not partial.is_file() or partial.stat().st_size == 0:
            raise FfmpegError(f"No frame could be read from {source.name}")
        os.replace(partial, dest)
    finally:
        partial.unlink(missing_ok=True)
