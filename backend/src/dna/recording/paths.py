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


def allow_any_recording_path() -> bool:
    """Whether users may keep recordings anywhere the backend can write.

    From ``DNA_RECORDING_ALLOW_ANY_PATH``. Meant for a backend running on the
    user's own machine; on a shared server it would let any user make the
    server write wherever it has permission to.
    """
    return os.getenv("DNA_RECORDING_ALLOW_ANY_PATH", "false").lower() == "true"


def resolve_recording_folder(choice: str) -> Path:
    """The folder a user's recordings go in, from the location they chose.

    An empty choice is the deployment's root. Otherwise the choice must be an
    absolute path when any path is allowed, or a folder inside the root (given
    relative to it, or absolute) when it is not. Raises ``ValueError`` with a
    message safe to show the user.
    """
    root = recording_root()
    choice = choice.strip()
    if not choice:
        return root
    if "\x00" in choice:
        raise ValueError("The recording location is not a valid path")

    chosen = Path(choice).expanduser()
    if allow_any_recording_path():
        if not chosen.is_absolute():
            raise ValueError("The recording location must be an absolute path")
        return chosen.resolve()

    resolved = (chosen if chosen.is_absolute() else root / chosen).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"The recording location must be inside {root}")
    return resolved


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
