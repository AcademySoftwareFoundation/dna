"""Storage Provider Base.

Abstract base class for storage providers and factory function.
"""

import os
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from dna.models.draft_note import DraftNote, DraftNoteUpdate
    from dna.models.playlist_metadata import PlaylistMetadata, PlaylistMetadataUpdate
    from dna.models.project_glossary import ProjectGlossary, ProjectGlossaryUpdate
    from dna.models.published_transcript import (
        PublishedTranscript,
        PublishedTranscriptUpdate,
    )
    from dna.models.qc_check import NoteQCCheck, NoteQCCheckCreate, NoteQCCheckUpdate
    from dna.models.recording_session import RecordingSession
    from dna.models.session import Session
    from dna.models.stored_segment import (
        SpeakerRename,
        StoredSegment,
        StoredSegmentCreate,
    )
    from dna.models.user_settings import UserSettings, UserSettingsUpdate


class StorageProviderBase:
    """Abstract base class for storage providers."""

    async def get_draft_notes_for_version(
        self, playlist_id: str, version_id: str
    ) -> list["DraftNote"]:
        """Get all draft notes for a playlist/version (all users)."""
        raise NotImplementedError()

    async def get_draft_notes_for_playlist(self, playlist_id: str) -> list["DraftNote"]:
        """Get all draft notes for a playlist (all users, all versions)."""
        raise NotImplementedError()

    async def get_draft_note(
        self, user_email: str, playlist_id: str, version_id: str
    ) -> Optional["DraftNote"]:
        """Get a draft note by composite key (user_email, playlist_id, version_id)."""
        raise NotImplementedError()

    async def clear_draft_version_status(
        self, playlist_id: str, version_id: str
    ) -> int:
        """Clear pending version_status on all draft notes for a version.

        Must not modify publish/edited state. Returns the number of drafts
        updated.
        """
        raise NotImplementedError()

    async def upsert_draft_note(
        self,
        user_email: str,
        playlist_id: str,
        version_id: str,
        data: "DraftNoteUpdate",
    ) -> "DraftNote":
        """Create or update a draft note."""
        raise NotImplementedError()

    async def upsert_published_note(
        self,
        user_email: str,
        playlist_id: str,
        version_id: str,
        data: "DraftNoteUpdate",
    ) -> "DraftNote":
        """Upsert a published note (sync from ShotGrid)."""
        raise NotImplementedError()

    async def delete_draft_note(
        self, user_email: str, playlist_id: str, version_id: str
    ) -> bool:
        """Delete a draft note. Returns True if deleted."""
        raise NotImplementedError()

    async def get_playlist_metadata(
        self, playlist_id: str
    ) -> Optional["PlaylistMetadata"]:
        """Get playlist metadata by playlist ID."""
        raise NotImplementedError()

    async def upsert_playlist_metadata(
        self, playlist_id: str, data: "PlaylistMetadataUpdate"
    ) -> "PlaylistMetadata":
        """Create or update playlist-local metadata."""
        raise NotImplementedError()

    async def delete_playlist_metadata(self, playlist_id: str) -> bool:
        """Delete playlist metadata. Returns True if deleted."""
        raise NotImplementedError()

    async def create_session(self, data: dict) -> "Session":
        """Create a DNA session document."""
        raise NotImplementedError()

    async def get_session(self, session_id: str) -> Optional["Session"]:
        """Get a DNA session by internal ID."""
        raise NotImplementedError()

    async def get_sessions_for_project(self, project_id: str) -> list["Session"]:
        """List DNA sessions for a project."""
        raise NotImplementedError()

    async def get_session_by_external_id(self, external_id: str) -> Optional["Session"]:
        """Get a DNA session by external provider ID."""
        raise NotImplementedError()

    async def get_session_by_meeting_id(self, meeting_id: str) -> Optional["Session"]:
        """Get the DNA session that owns a meeting_id."""
        raise NotImplementedError()

    async def get_implicit_session_for_playlist(
        self, project_id: str, playlist_id: str
    ) -> Optional["Session"]:
        """Find an implicit (external_id=null) session for exactly one playlist."""
        raise NotImplementedError()

    async def get_sessions_containing_playlist(
        self, playlist_id: str
    ) -> list["Session"]:
        """List DNA sessions that include ``playlist_id`` in playlist_ids."""
        raise NotImplementedError()

    async def update_session(
        self, session_id: str, update_fields: dict, unset_fields: Optional[dict] = None
    ) -> Optional["Session"]:
        """Patch a DNA session. Returns None if not found."""
        raise NotImplementedError()

    async def upsert_segment(
        self,
        playlist_id: str,
        version_id: str,
        segment_id: str,
        data: "StoredSegmentCreate",
        speaker_renames: Optional[list["SpeakerRename"]] = None,
    ) -> tuple["StoredSegment", bool]:
        """Create or update a segment. Returns (segment, is_new).

        ``speaker_renames`` are the session's rename rules; a segment whose
        speaker matches one is stored under the chosen name.
        """
        raise NotImplementedError()

    async def rename_speaker(
        self,
        playlist_ids: list[str],
        original: str,
        name: str,
        edited_by: str,
    ) -> int:
        """Rename a speaker on stored segments in these playlists.

        Matches on the transcriber's original attribution. ``name == original``
        undoes an earlier rename. Returns the number of segments changed.
        """
        raise NotImplementedError()

    async def edit_segment(
        self,
        playlist_id: str,
        version_id: str,
        segment_id: str,
        edited_by: str,
        text: Optional[str] = None,
        speaker: Optional[str] = None,
    ) -> Optional["StoredSegment"]:
        """Apply a user edit, keeping the transcriber's original for revert.

        Returns None if the segment does not exist.
        """
        raise NotImplementedError()

    async def revert_segment(
        self, playlist_id: str, version_id: str, segment_id: str
    ) -> Optional["StoredSegment"]:
        """Restore a segment's original text and speaker. None if not found."""
        raise NotImplementedError()

    async def get_segments_for_version(
        self, playlist_id: str, version_id: str
    ) -> list["StoredSegment"]:
        """Get all segments for a version, ordered by start time."""
        raise NotImplementedError()

    async def get_user_settings(self, user_email: str) -> Optional["UserSettings"]:
        """Get user settings by email."""
        raise NotImplementedError()

    async def upsert_user_settings(
        self, user_email: str, data: "UserSettingsUpdate"
    ) -> "UserSettings":
        """Create or update user settings."""
        raise NotImplementedError()

    async def delete_user_settings(self, user_email: str) -> bool:
        """Delete user settings. Returns True if deleted."""
        raise NotImplementedError()

    async def get_project_glossary(
        self, project_id: str
    ) -> Optional["ProjectGlossary"]:
        """Get the glossary for a project by id."""
        raise NotImplementedError()

    async def upsert_project_glossary(
        self, project_id: str, data: "ProjectGlossaryUpdate"
    ) -> "ProjectGlossary":
        """Create or update the glossary for a project."""
        raise NotImplementedError()

    async def get_published_transcript(
        self, playlist_id: str, version_id: str, meeting_id: str
    ) -> Optional["PublishedTranscript"]:
        """Get the published-transcript record for a (playlist, version, meeting)."""
        raise NotImplementedError()

    async def get_published_transcripts_for_playlist(
        self, playlist_id: str
    ) -> list["PublishedTranscript"]:
        """Get every published-transcript record for a playlist."""
        raise NotImplementedError()

    async def upsert_published_transcript(
        self, data: "PublishedTranscriptUpdate"
    ) -> "PublishedTranscript":
        """Create or update the published-transcript record.

        Upsert key is (playlist_id, version_id, meeting_id). A re-publish with a
        different body_hash overwrites the existing row rather than inserting.
        """
        raise NotImplementedError()

    async def create_recording_session(self, data: dict) -> "RecordingSession":
        """Create a recording session from its initial fields."""
        raise NotImplementedError()

    async def get_recording_session(
        self, recording_id: str
    ) -> Optional["RecordingSession"]:
        """Get a recording session by ID."""
        raise NotImplementedError()

    async def get_recording_sessions_for_session(
        self, session_id: str, states: Optional[list[str]] = None
    ) -> list["RecordingSession"]:
        """Recording sessions of a DNA session, oldest first.

        ``states`` limits the result to recordings in one of those states.
        """
        raise NotImplementedError()

    async def update_recording_session(
        self, recording_id: str, update_fields: dict
    ) -> Optional["RecordingSession"]:
        """Set fields on a recording session. Returns None if it is not found."""
        raise NotImplementedError()

    async def update_recording_sessions_in_state(
        self, state: str, update_fields: dict
    ) -> int:
        """Set fields on every recording session in ``state``.

        Returns how many were changed.
        """
        raise NotImplementedError()

    async def append_recording_event(
        self, recording_id: str, event: dict
    ) -> Optional["RecordingSession"]:
        """Append an event to a recording session's log, atomically."""
        raise NotImplementedError()

    async def get_qc_checks(self, user_email: str) -> list["NoteQCCheck"]:
        """List QC checks for a user; seeds default checks when none exist."""
        raise NotImplementedError()

    async def create_qc_check(
        self, user_email: str, data: "NoteQCCheckCreate"
    ) -> "NoteQCCheck":
        """Create a QC check."""
        raise NotImplementedError()

    async def update_qc_check(
        self, user_email: str, check_id: str, data: "NoteQCCheckUpdate"
    ) -> Optional["NoteQCCheck"]:
        """Update a QC check owned by the user. Returns None if not found."""
        raise NotImplementedError()

    async def delete_qc_check(self, user_email: str, check_id: str) -> bool:
        """Delete a QC check. Returns True if deleted."""
        raise NotImplementedError()


def get_storage_provider() -> StorageProviderBase:
    """Factory function to get the configured storage provider."""
    provider_type = os.getenv("STORAGE_PROVIDER", "mongodb")

    if provider_type == "mongodb":
        from dna.storage_providers.mongodb import MongoDBStorageProvider

        return MongoDBStorageProvider()

    raise ValueError(f"Unknown storage provider: {provider_type}")
