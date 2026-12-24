"""Where recordings are kept on disk, and what the files are called.

Recordings are kept permanently and laid out to be browsed without DNA::

    <root>/<project>/<session>_<YYYY-MM-DD>/<version>_recording_<YYYY-MM-DD>_<HHMMSS>_clip01.mp4
"""

import os
import re
from datetime import date, datetime
from pathlib import Path

DEFAULT_RECORDING_ROOT = "recordings"

# Characters that are unsafe in a file name on Windows, macOS or Linux.
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def recording_root() -> Path:
    """Folder all recordings live under, from ``DNA_RECORDING_ROOT``.

    Defaults to ``recordings`` beside the backend (a mounted volume in
    Docker).
    """
    return Path(os.getenv("DNA_RECORDING_ROOT") or DEFAULT_RECORDING_ROOT).resolve()


def safe_name(label: str, fallback: str = "untitled") -> str:
    """``label`` as a single path component that is valid on every platform.

    Separators and reserved characters become underscores, so a label can
    never climb out of the folder it is placed in.
    """
    cleaned = _UNSAFE.sub("_", label).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or fallback


def session_folder(root: Path, project: str, session: str, day: date) -> Path:
    """Folder holding one recording's files."""
    return root / safe_name(project) / f"{safe_name(session)}_{day.isoformat()}"


def clip_filename(version: str, started: datetime, clip_index: int) -> str:
    """File name of one clip of a version."""
    return f"{clip_name(version, started, clip_index)}.mp4"


def clip_name(version: str, started: datetime, clip_index: int) -> str:
    """Name of one clip of a version, without an extension.

    ``started`` is when the recording began. Its time of day (UTC) keeps a
    second recording of the same version on the same day from replacing the
    first. ``clip_index`` counts the visits to the version within the
    recording.
    """
    return (
        f"{safe_name(version)}_recording_{started:%Y-%m-%d_%H%M%S}"
        f"_clip{clip_index:02d}"
    )
