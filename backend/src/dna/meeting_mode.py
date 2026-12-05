"""Meeting mode configuration.

A deployment always supports video-conference meetings. In-room transcription
(a microphone captured in the web app) is opt-in through
``DNA_ENABLE_IN_ROOM_TRANSCRIPTION`` and runs alongside the video-conference
route rather than replacing it, so the mode is chosen per user and recorded per
session instead of being fixed for the whole process.
"""

import logging
import os

from dna.models.transcription import MeetingMode, TranscriptionCapabilitiesResponse

logger = logging.getLogger(__name__)


def in_room_transcription_enabled() -> bool:
    """Whether this deployment offers in-room transcription."""
    return os.getenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "false").lower() == "true"


def in_room_speaker_detection_enabled() -> bool:
    """Whether in-room recordings ask the transcriber to tell voices apart.

    On unless ``DNA_IN_ROOM_SPEAKER_DETECTION`` turns it off.
    """
    if not in_room_transcription_enabled():
        return False
    raw = os.getenv("DNA_IN_ROOM_SPEAKER_DETECTION", "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def available_meeting_modes() -> list[MeetingMode]:
    modes = [MeetingMode.VIDEO_CONFERENCE]
    if in_room_transcription_enabled():
        modes.append(MeetingMode.IN_ROOM)
    return modes


def default_meeting_mode() -> MeetingMode:
    """Mode for users with no saved choice, from ``DNA_DEFAULT_MEETING_MODE``.

    Falls back to video conference when the variable is unset, unrecognised, or
    names a mode this deployment does not offer.
    """
    raw = os.getenv("DNA_DEFAULT_MEETING_MODE", "").strip().lower()
    if not raw:
        return MeetingMode.VIDEO_CONFERENCE
    try:
        mode = MeetingMode(raw)
    except ValueError:
        logger.warning(
            "Ignoring DNA_DEFAULT_MEETING_MODE=%r: expected one of %s",
            raw,
            [m.value for m in MeetingMode],
        )
        return MeetingMode.VIDEO_CONFERENCE
    if mode not in available_meeting_modes():
        logger.warning(
            "Ignoring DNA_DEFAULT_MEETING_MODE=%s: that mode is not enabled", raw
        )
        return MeetingMode.VIDEO_CONFERENCE
    return mode


def get_transcription_capabilities() -> TranscriptionCapabilitiesResponse:
    return TranscriptionCapabilitiesResponse(
        meeting_modes=available_meeting_modes(),
        default_meeting_mode=default_meeting_mode(),
        in_room_speaker_detection=in_room_speaker_detection_enabled(),
    )
