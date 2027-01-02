"""Recording session models.

A recording session collects everything one audio/video recording of a review
needs, whatever captured it: the media, a log of which version was in review
when, and how each sender's clock relates to the session's own timeline.

Times on that timeline ("session time") are seconds since ``t0``, the instant
the recording began. Nothing here is specific to one review tool.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The clock DNA stamps with when a sender does not report a time of its own.
SERVER_CLOCK = "server"
# The clock of whoever is sending the recording (a review tool plugin).
CLIENT_CLOCK = "client"


class RecordingState(str, Enum):
    """Where a recording session is in its life."""

    RECORDING = "recording"
    # Stopped; the media has not all arrived yet.
    AWAITING_MEDIA = "awaiting_media"
    SEGMENTING = "segmenting"
    # Clips are cut and can be published.
    READY = "ready"
    FAILED = "failed"


class TrackKind(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"


class ClockAnchor(BaseModel):
    """One instant known on both a sender's clock and the session timeline."""

    source_time: float = Field(
        description="The instant on the sender's clock, in seconds"
    )
    session_time: float = Field(
        description="The same instant in seconds since the recording began"
    )


class ClockMapping(BaseModel):
    """How one sender's clock maps onto the session timeline.

    A single anchor fixes the offset. More anchors also correct drift between
    them (see ``dna.recording.clock.to_session_time``).
    """

    anchors: list[ClockAnchor] = Field(
        description="Known pairs, in ascending source_time order"
    )


class RecordingTrack(BaseModel):
    """One stream of audio or video within a recording."""

    id: str = Field(description="Track ID, unique within the recording")
    kind: TrackKind = Field(description="Whether the track is video or audio")
    role: Optional[str] = Field(
        default=None,
        description="What the track shows or hears, e.g. `screen`, `camera`, `mic`",
    )
    clock: str = Field(
        default=CLIENT_CLOCK,
        description="Name of the clock the track's timestamps are in",
    )


class RecordingPart(BaseModel):
    """One media file of a recording.

    A recording delivered whole is a single part; one sent in chunks, or
    interrupted and resumed, is several. A file may carry more than one track
    (video with its audio).
    """

    index: int = Field(description="Position of the part within the recording")
    path: str = Field(description="Where the file is stored")
    track_ids: list[str] = Field(description="Tracks the file carries")
    start: float = Field(description="Session time of the file's first frame")
    duration: Optional[float] = Field(
        default=None, description="Length of the file in seconds, once known"
    )


class RecordingSegment(BaseModel):
    """One clip cut from a recording: a single visit to a version."""

    playlist_id: Optional[str] = Field(
        default=None, description="Playlist holding the version"
    )
    version_id: str = Field(description="Version that was in review")
    clip_index: int = Field(
        description="1 for the first visit to the version in this recording, "
        "2 for the next, and so on"
    )
    start: float = Field(description="Session time the clip starts at")
    end: float = Field(description="Session time the clip ends at")
    name: str = Field(description="Name of the clip, without a file extension")
    path: str = Field(description="Where the clip is stored")
    published_version_id: Optional[str] = Field(
        default=None,
        description="ID of the version the clip was uploaded to in the "
        "tracking system. Null until it is published.",
    )
    published_entity_id: Optional[str] = Field(
        default=None,
        description="ID of the transcript row the clip is linked from in the "
        "tracking system. Null until it is linked.",
    )
    published_at: Optional[datetime] = Field(
        default=None, description="When the clip was published"
    )


class InReviewEvent(BaseModel):
    """The version in review changed at a point in the recording."""

    session_time: float = Field(
        description="When it changed, in seconds since the recording began"
    )
    playlist_id: Optional[str] = Field(
        default=None, description="Playlist holding the version; null when cleared"
    )
    version_id: Optional[str] = Field(
        default=None,
        description="Version that came into review; null when in-review was cleared",
    )
    clock: str = Field(description="Name of the clock the change was timed on")
    source_time: float = Field(
        description="When it changed on that clock, as seconds since the Unix epoch"
    )
    received_at: datetime = Field(description="When DNA received the change")


class RecordingSession(BaseModel):
    """One audio/video recording of a review, linked to a DNA session."""

    model_config = ConfigDict(
        populate_by_name=True,
        json_schema_extra={
            "examples": [
                {
                    "_id": "67f0c31be4b0a1b2c3d4e901",
                    "session_id": "67f0c31be4b0a1b2c3d4e701",
                    "source": "rv",
                    "state": "recording",
                    "t0": "2026-10-14T17:00:00Z",
                    "started_by": "ada@example.com",
                    "clocks": {
                        "server": {
                            "anchors": [
                                {"source_time": 1791997200.0, "session_time": 0.0}
                            ]
                        }
                    },
                    "tracks": [{"id": "screen", "kind": "video", "role": "screen"}],
                    "parts": [],
                    "events": [
                        {
                            "session_time": 0.0,
                            "playlist_id": "45",
                            "version_id": "6990",
                            "clock": "server",
                            "source_time": 1791997200.0,
                            "received_at": "2026-10-14T17:00:00Z",
                        }
                    ],
                    "duration": None,
                    "media_complete": False,
                    "folder": None,
                    "segments": [],
                    "error": None,
                }
            ]
        },
    )

    id: str = Field(alias="_id", description="Recording session ID")
    session_id: str = Field(description="DNA session the recording belongs to")
    source: str = Field(
        description="What is sending the recording, e.g. `rv`. A label only: "
        "DNA treats every source alike."
    )
    state: RecordingState = Field(description="Where the recording is in its life")
    t0: datetime = Field(description="When the recording began, on DNA's clock")
    started_by: str = Field(description="Email of the user who started it")
    clocks: dict[str, ClockMapping] = Field(
        default_factory=dict,
        description="Each sender clock's mapping onto the session timeline, by name",
    )
    tracks: list[RecordingTrack] = Field(
        default_factory=list, description="Audio and video tracks of the recording"
    )
    parts: list[RecordingPart] = Field(
        default_factory=list, description="Media files received so far"
    )
    events: list[InReviewEvent] = Field(
        default_factory=list,
        description="In-review changes during the recording, in arrival order",
    )
    duration: Optional[float] = Field(
        default=None,
        description="Length of the recording in seconds. Null until it is stopped.",
    )
    media_complete: bool = Field(
        default=False,
        description="Whether the sender has delivered the last of the media",
    )
    folder: Optional[str] = Field(
        default=None,
        description="Folder the recording's files are kept in. Null until "
        "media has been received.",
    )
    segments: list[RecordingSegment] = Field(
        default_factory=list,
        description="Clips cut from the recording, one per visit to a version. "
        "Empty until the recording is ready.",
    )
    error: Optional[str] = Field(
        default=None, description="Why the recording failed, when it has"
    )
    created_at: Optional[datetime] = Field(default=None, description="Creation time")
    updated_at: Optional[datetime] = Field(default=None, description="Last update time")


class RecordingTrackRequest(BaseModel):
    """A track the sender intends to deliver."""

    id: str = Field(description="Track ID, unique within the recording")
    kind: TrackKind = Field(description="Whether the track is video or audio")
    role: Optional[str] = Field(
        default=None,
        description="What the track shows or hears, e.g. `screen`, `camera`, `mic`",
    )


class CreateRecordingSessionRequest(BaseModel):
    """Start a recording session on a DNA session."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source": "rv",
                    "client_started_at": "2026-10-14T17:00:00.250Z",
                    "tracks": [
                        {"id": "screen", "kind": "video", "role": "screen"},
                        {"id": "mic", "kind": "audio", "role": "mic"},
                    ],
                }
            ]
        }
    )

    source: str = Field(
        min_length=1,
        max_length=64,
        description="What is sending the recording, e.g. `rv`",
    )
    client_started_at: Optional[datetime] = Field(
        default=None,
        description="When the sender began recording, on the sender's own "
        "clock. Send it when the sender will also time in-review changes and "
        "media on that clock, so DNA never has to reconcile it with its own. "
        "Omit it to have DNA time everything on arrival.",
    )
    tracks: list[RecordingTrackRequest] = Field(
        default_factory=list, description="Tracks the sender intends to deliver"
    )
    live_audio: bool = Field(
        default=False,
        description="Take the recording's sound from the audio streaming to "
        "the session for transcription (`/ws/sessions/{id}/audio`), for a "
        "sender that records only the picture. DNA keeps that audio while "
        "the recording runs and puts it in the clips. Do not declare an "
        "audio track of your own as well.",
    )

    @model_validator(mode="after")
    def _track_ids_are_unique(self) -> "CreateRecordingSessionRequest":
        ids = [track.id for track in self.tracks]
        if len(set(ids)) != len(ids):
            raise ValueError("Track IDs must be unique within a recording")
        return self


class StopRecordingSessionRequest(BaseModel):
    """Stop a recording session."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"occurred_at": "2026-10-14T17:42:10.500Z"}]}
    )

    occurred_at: Optional[datetime] = Field(
        default=None,
        description="When recording stopped, on the sender's clock. Used only "
        "when the recording was started with `client_started_at`; otherwise "
        "DNA uses the time the request arrives.",
    )


class RecordedInReviewChange(BaseModel):
    """An in-review change that happened earlier in a recording."""

    playlist_id: Optional[str] = Field(
        default=None, description="Playlist holding the version"
    )
    version_id: Optional[str] = Field(
        default=None,
        description="Version that came into review; null when in-review was cleared",
    )
    occurred_at: datetime = Field(
        description="When it changed, on the sender's clock if the recording "
        "was started with `client_started_at`, otherwise in UTC"
    )


class RecordedInReviewChangesRequest(BaseModel):
    """In-review changes to add to a recording's log after the fact."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "events": [
                        {
                            "playlist_id": "45",
                            "version_id": "6990",
                            "occurred_at": "2026-10-14T17:00:05Z",
                        },
                        {
                            "playlist_id": "45",
                            "version_id": "6991",
                            "occurred_at": "2026-10-14T17:04:30Z",
                        },
                    ]
                }
            ]
        }
    )

    events: list[RecordedInReviewChange] = Field(
        min_length=1, max_length=1000, description="The changes, in any order"
    )


class RecordingClip(BaseModel):
    """A recording clip of a version, as listed for clients."""

    recording_id: str = Field(description="Recording session the clip was cut from")
    version_id: str = Field(description="Reviewed version the clip shows")
    name: str = Field(description="Name of the clip, without a file extension")
    clip_index: int = Field(
        description="Which visit to the version within its recording, from 1"
    )
    duration: float = Field(description="Length of the clip in seconds")
    published: bool = Field(
        description="Whether the clip is in the tracking system and linked"
    )
    published_version_id: Optional[str] = Field(
        default=None, description="ID of the clip's version in the tracking system"
    )


class VersionRecordingClips(BaseModel):
    """The recording clips of one version on a playlist."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "version_id": "6990",
                    "clips": [
                        {
                            "recording_id": "67f0c31be4b0a1b2c3d4e901",
                            "version_id": "6990",
                            "name": "mk020_0010_comp_v003_recording_"
                            "2026-10-14_170000_clip01",
                            "clip_index": 1,
                            "duration": 184.5,
                            "published": False,
                            "published_version_id": None,
                        }
                    ],
                }
            ]
        }
    )

    version_id: str = Field(description="Version the clips are of")
    clips: list[RecordingClip] = Field(description="The clips, oldest first")


class PublishRecordingRequest(BaseModel):
    """Request to publish a version's recording clips."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"version_id": "6990"}]})

    version_id: str = Field(description="Version whose clips to publish")


class PublishRecordingResponse(BaseModel):
    """Response from the publish-recording endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "entity_id": "312",
                    "outcome": "published",
                    "published_count": 2,
                    "skipped_count": 0,
                    "clip_version_ids": ["9120", "9121"],
                }
            ]
        }
    )

    entity_id: str = Field(
        description="ID of the transcript row the clips are linked from"
    )
    outcome: str = Field(
        description="`published` when at least one clip was sent, `skipped` "
        "when every clip had been published already"
    )
    published_count: int = Field(description="Clips published by this request")
    skipped_count: int = Field(description="Clips that had been published already")
    clip_version_ids: list[str] = Field(
        description="IDs of the version's clip versions in the tracking system"
    )


class RecorderAudio(str, Enum):
    """Where a recording started from DNA takes its sound from."""

    RECORDER = "recorder"
    LIVE = "live"


class RecorderStartRequest(BaseModel):
    """How the recorder should record."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"audio": "live"}]})

    audio: RecorderAudio = Field(
        default=RecorderAudio.RECORDER,
        description="`recorder`: the recorder's own microphone, which it also "
        "streams for transcription. `live`: the recorder records only the "
        "picture, and the sound is the audio streaming to the session from "
        "elsewhere (`/ws/sessions/{id}/audio`), such as the browser of "
        "whoever asked.",
    )


class RecorderStatus(BaseModel):
    """Whether a sender is connected that DNA can ask to record a session."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "connected": True,
                    "user": "driver@example.com",
                    "source": "rv",
                    "connected_at": "2026-10-14T17:00:00Z",
                    "paused": False,
                    "phase": "recording",
                    "progress": None,
                    "microphone": "Recording and transcribing",
                }
            ]
        }
    )

    connected: bool = Field(
        description="Whether a recorder is connected. Start and stop requests "
        "are refused with 409 when it is not."
    )
    user: Optional[str] = Field(
        default=None, description="Who the recorder is signed in as"
    )
    source: Optional[str] = Field(
        default=None, description="What the recorder is, e.g. `rv`"
    )
    connected_at: Optional[datetime] = Field(
        default=None, description="When the recorder connected"
    )
    paused: bool = Field(
        default=False,
        description="Whether recording was paused from DNA. Pausing ends the "
        "recording under way; resuming starts a new one.",
    )
    phase: Optional[str] = Field(
        default=None,
        description="What the recorder says it is doing: `idle`, `starting`, "
        "`recording`, `saving` (finishing its file) or `uploading`",
    )
    progress: Optional[int] = Field(
        default=None,
        ge=0,
        le=100,
        description="Percent of the recording uploaded, while `uploading`",
    )
    microphone: Optional[str] = Field(
        default=None,
        description="What the recorder says its microphone is doing, in words "
        "to show as they are",
    )


class RecordingConfig(BaseModel):
    """How this deployment keeps recordings."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"root": "/data/recordings", "allow_any_path": False}]
        }
    )

    root: str = Field(
        description="Folder on the DNA server that recordings are kept under "
        "by default"
    )
    allow_any_path: bool = Field(
        description="Whether a user may choose a recording location outside "
        "`root`. False on shared servers; true where the backend runs on the "
        "user's own machine."
    )
