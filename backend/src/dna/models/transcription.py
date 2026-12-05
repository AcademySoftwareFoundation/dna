"""Transcription Models.

Pydantic models for transcription bot sessions and events.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

_MEETING = {"platform": "google_meet", "meeting_id": "abc-defg-hij"}
_SEGMENT_EXAMPLE = {
    "text": "Alex, can you take the edge on 1042?",
    "speaker": "Sam Reviewer",
    "start_time": 812.4,
    "end_time": 815.1,
    "timestamp": "2026-10-14T17:13:32.400Z",
}


class Platform(str, Enum):
    """Supported meeting platforms."""

    GOOGLE_MEET = "google_meet"
    TEAMS = "teams"
    ZOOM = "zoom"


class MeetingMode(str, Enum):
    """How a review meeting is held, which decides where its audio comes from.

    ``video_conference``: a call transcribed by a meeting bot or the browser
    extension. ``in_room``: everyone shares a room and DNA transcribes a
    microphone captured in the web app.
    """

    VIDEO_CONFERENCE = "video_conference"
    IN_ROOM = "in_room"


class BotStatusEnum(str, Enum):
    """Bot lifecycle status values."""

    IDLE = "idle"
    JOINING = "joining"
    WAITING_ROOM = "waiting_room"
    IN_CALL = "in_call"
    TRANSCRIBING = "transcribing"
    FAILED = "failed"
    STOPPED = "stopped"
    COMPLETED = "completed"


class DispatchBotRequest(BaseModel):
    """Request to dispatch a bot to a meeting."""

    # Google Meet stays first: the docs explorer shows examples[0].
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    **_MEETING,
                    "bot_name": "DNA Notes",
                    "language": "en",
                },
                {
                    "platform": "zoom",
                    "meeting_id": "81234567890",
                    "meeting_url": "https://zoom.us/j/81234567890?pwd=abc123",
                },
            ]
        }
    )

    platform: Platform
    meeting_id: str = Field(..., description="Native meeting ID for the platform")
    playlist_id: Optional[str] = Field(
        default=None,
        description="Optional playlist hint for the bot session response. "
        "When omitted, the DNA session's in-review or first linked playlist is used.",
    )
    passcode: Optional[str] = Field(
        default=None, description="Passcode for Teams or Zoom meetings"
    )
    meeting_url: Optional[str] = Field(
        default=None,
        description="Join link as pasted by the user (sent for Zoom meetings)",
    )
    bot_name: Optional[str] = Field(default=None, description="Custom name for the bot")
    language: Optional[str] = Field(
        default=None,
        description="ISO 639-1 code to force on the transcriber (one of "
        "`GET /transcription/languages`); omit to auto-detect per window. The "
        "web app sends the reviewer's saved `transcription_language`.",
    )


class BotStatus(BaseModel):
    """Current status of a transcription bot."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    **_MEETING,
                    "status": "transcribing",
                    "message": None,
                    "updated_at": "2026-10-14T17:06:40.212Z",
                }
            ]
        }
    )

    platform: Platform
    meeting_id: str
    status: BotStatusEnum
    message: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class BotSession(BaseModel):
    """Represents an active or completed bot session."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    **_MEETING,
                    "playlist_id": "45",
                    "status": "joining",
                    "vexa_meeting_id": 1842,
                    "bot_name": "DNA Notes",
                    "language": None,
                    "created_at": "2026-10-14T17:05:58.901Z",
                    "updated_at": "2026-10-14T17:05:58.901Z",
                }
            ]
        }
    )

    platform: Platform
    meeting_id: str
    playlist_id: str
    status: BotStatusEnum
    vexa_meeting_id: Optional[int] = None
    bot_name: Optional[str] = None
    language: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class TranscriptSegment(BaseModel):
    """A single segment of transcribed speech."""

    model_config = ConfigDict(json_schema_extra={"examples": [_SEGMENT_EXAMPLE]})

    text: str
    speaker: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class Transcript(BaseModel):
    """Full transcript for a meeting."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    **_MEETING,
                    "segments": [_SEGMENT_EXAMPLE],
                    "language": "en",
                    "duration": 2710.5,
                }
            ]
        }
    )

    platform: Platform
    meeting_id: str
    segments: list[TranscriptSegment] = Field(default_factory=list)
    language: Optional[str] = None
    duration: Optional[float] = None


class TranscriptionLanguage(BaseModel):
    """A language the transcription provider can be asked to transcribe in."""

    code: str = Field(
        ...,
        description="ISO 639-1 code passed to the transcriber at session start; "
        "the empty string means auto-detect per window",
    )
    label: str = Field(..., description="Display name for the Settings dropdown")


class TranscriptionLanguagesResponse(BaseModel):
    """Languages offered in Settings → Transcription, as reported by the provider."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "languages": [
                        {"code": "en", "label": "English"},
                        {"code": "es", "label": "Spanish"},
                        {"code": "", "label": "Auto-detect"},
                    ],
                    "default": "en",
                }
            ]
        }
    )

    languages: list[TranscriptionLanguage]
    default: str = Field(
        ...,
        description="Code pre-selected for users who have not chosen a language",
    )


# Sentinel for "let the transcriber detect the language per window". Sent as an
# absent `language` on bot dispatch and stored as "" in user settings.
AUTO_DETECT_LANGUAGE = ""

# Dailies are overwhelmingly English; fixing the language skips Whisper's
# per-window detection pass (latency) and prevents mid-session flips (accuracy).
DEFAULT_TRANSCRIPTION_LANGUAGE = "en"

# Whisper's best-supported subset. Providers that can query their backend for
# the loaded model's languages override `get_transcription_languages` instead
# of editing this list.
DEFAULT_TRANSCRIPTION_LANGUAGES: list[TranscriptionLanguage] = [
    TranscriptionLanguage(code="en", label="English"),
    TranscriptionLanguage(code="es", label="Spanish"),
    TranscriptionLanguage(code="fr", label="French"),
    TranscriptionLanguage(code="de", label="German"),
    TranscriptionLanguage(code="it", label="Italian"),
    TranscriptionLanguage(code="pt", label="Portuguese"),
    TranscriptionLanguage(code="ja", label="Japanese"),
    TranscriptionLanguage(code="ko", label="Korean"),
    TranscriptionLanguage(code="zh", label="Chinese"),
    TranscriptionLanguage(code="hi", label="Hindi"),
    TranscriptionLanguage(code=AUTO_DETECT_LANGUAGE, label="Auto-detect"),
]


class TranscriptionCapabilitiesResponse(BaseModel):
    """Which meeting modes this deployment can transcribe."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "meeting_modes": ["video_conference", "in_room"],
                    "default_meeting_mode": "video_conference",
                    "in_room_speaker_detection": True,
                }
            ]
        }
    )

    meeting_modes: list[MeetingMode] = Field(
        ...,
        description="Meeting modes available on this deployment. "
        "`video_conference` is always present; `in_room` appears when "
        "`DNA_ENABLE_IN_ROOM_TRANSCRIPTION` is on.",
    )
    default_meeting_mode: MeetingMode = Field(
        ...,
        description="Mode used for a user who has not chosen one in Settings "
        "(`DNA_DEFAULT_MEETING_MODE`). Always one of `meeting_modes`.",
    )
    in_room_speaker_detection: bool = Field(
        default=False,
        description="Whether in-room recordings label segments `Speaker 1`, "
        "`Speaker 2`, ... (`DNA_IN_ROOM_SPEAKER_DETECTION`). When false every "
        "in-room segment is `Speaker`, and a client need not ask how many "
        "people are speaking.",
    )
