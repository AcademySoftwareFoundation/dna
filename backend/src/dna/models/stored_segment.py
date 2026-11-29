"""Stored Segment Models.

Pydantic models for transcription segments stored in MongoDB.

Backend operates as a passthrough for Vexa's transcript stream:
- `segment_id` is Vexa's stable id (e.g. "9b914779:speaker-1:72"), not a hash.
- Upsert key in MongoDB is `{segment_id, playlist_id, version_id}`.
- All Vexa fields (start_time, end_time, completed, language, ...) are preserved.
"""

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class StoredSegmentCreate(BaseModel):
    """Model for creating/upserting a stored segment (raw Vexa passthrough)."""

    segment_id: str = Field(
        ..., description="Vexa's stable segment id (e.g. '9b914779:speaker-1:72')"
    )
    text: str = Field(..., description="Transcript text content")
    speaker: Optional[str] = Field(default=None, description="Speaker identifier")
    language: Optional[str] = Field(default=None, description="Language code")
    start_time: Optional[float] = Field(
        default=None, description="Relative start time in seconds"
    )
    end_time: Optional[float] = Field(
        default=None, description="Relative end time in seconds"
    )
    completed: Optional[bool] = Field(
        default=True, description="Whether the segment is confirmed (vs draft)"
    )
    absolute_start_time: str = Field(
        ..., description="UTC timestamp (ISO 8601) of segment start"
    )
    absolute_end_time: str = Field(
        ..., description="UTC timestamp (ISO 8601) of segment end"
    )
    vexa_updated_at: Optional[str] = Field(
        default=None, description="Vexa's updated_at timestamp"
    )


class StoredSegment(BaseModel):
    """Full stored segment model with all fields."""

    model_config = ConfigDict(
        populate_by_name=True,
        json_schema_extra={
            "examples": [
                {
                    "_id": "67f0c40ae4b0a1b2c3d4e63b",
                    "segment_id": "9b914779:speaker-1:72",
                    "playlist_id": "45",
                    "version_id": "6990",
                    "text": "Alex, can you take the edge on 1042?",
                    "speaker": "Sam Reviewer",
                    "language": "en",
                    "start_time": 812.4,
                    "end_time": 815.1,
                    "completed": True,
                    "absolute_start_time": "2026-10-14T17:13:32.400Z",
                    "absolute_end_time": "2026-10-14T17:13:35.100Z",
                    "vexa_updated_at": "2026-10-14T17:13:36.020Z",
                    "created_at": "2026-10-14T17:13:36.105Z",
                    "updated_at": "2026-10-14T17:13:36.105Z",
                }
            ]
        },
    )

    id: str = Field(alias="_id")
    segment_id: str
    playlist_id: str
    version_id: str
    text: str
    speaker: Optional[str] = None
    language: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    completed: Optional[bool] = True
    absolute_start_time: str
    absolute_end_time: str
    vexa_updated_at: Optional[str] = None
    original_text: Optional[str] = Field(
        default=None,
        description="Transcriber's text, kept while the segment carries a user edit",
    )
    original_speaker: Optional[str] = Field(
        default=None,
        description="Transcriber's speaker, kept while the segment carries a user edit",
    )
    edited_at: Optional[datetime] = Field(
        default=None,
        description="When a user last edited this segment; null if unedited",
    )
    edited_by: Optional[str] = Field(
        default=None, description="Email of the user who last edited this segment"
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StoredSegmentEdit(BaseModel):
    """A user's correction to a stored segment. Omitted fields are left alone."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"text": "Alex, can you take the edge on 1042?"}]
        }
    )

    text: Optional[str] = Field(default=None, description="Corrected transcript text")
    speaker: Optional[str] = Field(default=None, description="Corrected speaker name")
