"""MongoDB Storage Provider.

MongoDB implementation of the storage provider interface using PyMongo's native async API.
"""

import os
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from pymongo import AsyncMongoClient, ReturnDocument, UpdateOne

from dna.models.draft_note import DraftNote, DraftNoteUpdate
from dna.models.playlist_metadata import PlaylistMetadata, PlaylistMetadataUpdate
from dna.models.project_glossary import ProjectGlossary, ProjectGlossaryUpdate
from dna.models.published_transcript import (
    PublishedTranscript,
    PublishedTranscriptUpdate,
)
from dna.models.qc_check import (
    DEFAULT_ACTION_ITEM_CHECK,
    NoteQCCheck,
    NoteQCCheckCreate,
    NoteQCCheckUpdate,
)
from dna.models.recording_session import RecordingSession
from dna.models.session import Session
from dna.models.stored_segment import (
    SpeakerRename,
    StoredSegment,
    StoredSegmentCreate,
)
from dna.models.user_settings import UserSettings, UserSettingsUpdate
from dna.storage_providers.storage_provider_base import StorageProviderBase
from dna.transcription_providers.transcription_provider_base import (
    TranscriptionProviderBase,
)


class MongoDBStorageProvider(StorageProviderBase):
    """MongoDB implementation of the storage provider."""

    def __init__(self) -> None:
        self._client: Optional[AsyncMongoClient[Any]] = None
        self._indexes_ensured = False

    async def ensure_indexes(self) -> None:
        """Create collection indexes. Idempotent; safe to call on every startup.

        The compound unique index on the `segments` upsert key makes
        `upsert_segment` O(log n) instead of a full-collection scan — at
        Vexa's refine-heavy write rate, scans become user-visible at ~100k
        segments and timeouts at ~1M.
        """
        if self._indexes_ensured:
            return
        await self.segments_collection.create_index(
            [("segment_id", 1), ("playlist_id", 1), ("version_id", 1)],
            unique=True,
            name="segments_upsert_key",
        )
        await self.segments_collection.create_index(
            [("playlist_id", 1), ("version_id", 1), ("absolute_start_time", 1)],
            name="segments_list_by_version",
        )
        await self.qc_checks_collection.create_index(
            [("user_email", 1)],
            name="qc_checks_by_user",
        )
        await self.project_glossaries_collection.create_index(
            [("project_id", 1)],
            unique=True,
            name="project_glossary_by_project",
        )
        await self.sessions_collection.create_index(
            [("project_id", 1)],
            name="sessions_by_project",
        )
        await self.sessions_collection.create_index(
            [("external_id", 1)],
            name="sessions_by_external_id",
            sparse=True,
        )
        await self.sessions_collection.create_index(
            [("meeting_id", 1)],
            name="sessions_by_meeting_id",
            unique=True,
            partialFilterExpression={"meeting_id": {"$type": "string"}},
        )
        await self.sessions_collection.create_index(
            [("playlist_ids", 1)],
            name="sessions_by_playlist",
        )
        await self.recording_sessions_collection.create_index(
            [("session_id", 1), ("state", 1)],
            name="recording_sessions_by_session",
        )
        self._indexes_ensured = True

    @property
    def client(self) -> AsyncMongoClient[Any]:
        if self._client is None:
            mongo_url = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
            self._client = AsyncMongoClient(mongo_url)
        return self._client

    @property
    def db(self) -> Any:
        return self.client.dna

    @property
    def draft_notes(self) -> Any:
        return self.db.draft_notes

    @property
    def playlist_metadata_collection(self) -> Any:
        return self.db.playlist_metadata

    @property
    def sessions_collection(self) -> Any:
        return self.db.sessions

    @property
    def segments_collection(self) -> Any:
        return self.db.segments

    def _doc_to_session(self, doc: dict[str, Any]) -> Session:
        doc = dict(doc)
        doc["_id"] = str(doc["_id"])
        return Session(**doc)

    @property
    def recording_sessions_collection(self) -> Any:
        return self.db.recording_sessions

    def _doc_to_recording_session(self, doc: dict[str, Any]) -> RecordingSession:
        doc = dict(doc)
        doc["_id"] = str(doc["_id"])
        return RecordingSession(**doc)

    @property
    def user_settings_collection(self) -> Any:
        return self.db.user_settings

    @property
    def published_transcripts_collection(self) -> Any:
        return self.db.published_transcripts

    @property
    def qc_checks_collection(self) -> Any:
        return self.db.qc_checks

    @property
    def project_glossaries_collection(self) -> Any:
        return self.db.project_glossaries

    def _build_query(
        self, user_email: str, playlist_id: str, version_id: str
    ) -> dict[str, Any]:
        """Build the composite key query."""
        return {
            "user_email": user_email,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }

    async def get_draft_notes_for_version(
        self, playlist_id: str, version_id: str
    ) -> list[DraftNote]:
        """Get all draft notes for a playlist/version (all users)."""
        query = {"playlist_id": playlist_id, "version_id": version_id}
        cursor = self.draft_notes.find(query)
        results = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(DraftNote(**doc))
        return results

    async def get_draft_notes_for_playlist(self, playlist_id: str) -> list[DraftNote]:
        """Get all draft notes for a playlist (all users, all versions)."""
        query = {"playlist_id": playlist_id}
        cursor = self.draft_notes.find(query)
        results = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(DraftNote(**doc))
        return results

    async def get_draft_note(
        self, user_email: str, playlist_id: str, version_id: str
    ) -> Optional[DraftNote]:
        query = {
            **self._build_query(user_email, playlist_id, version_id),
        }
        doc = await self.draft_notes.find_one(query)
        if doc:
            doc["_id"] = str(doc["_id"])
            return DraftNote(**doc)
        return None

    async def upsert_draft_note(
        self, user_email: str, playlist_id: str, version_id: str, data: DraftNoteUpdate
    ) -> DraftNote:
        now = datetime.now(timezone.utc)
        query = {
            **self._build_query(user_email, playlist_id, version_id),
        }

        update_data = data.model_dump(exclude_none=True)
        set_on_insert = {
            "created_at": now,
            "user_email": user_email,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }
        if "published" not in update_data:
            update_data["published"] = False

        update: dict[str, Any] = {
            "$set": {**update_data, "updated_at": now},
            "$setOnInsert": set_on_insert,
        }
        result = await self.draft_notes.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return DraftNote(**result)

    async def clear_draft_version_status(
        self, playlist_id: str, version_id: str
    ) -> int:
        now = datetime.now(timezone.utc)
        result = await self.draft_notes.update_many(
            {
                "playlist_id": playlist_id,
                "version_id": version_id,
                "version_status": {"$nin": [None, ""]},
            },
            {"$set": {"version_status": "", "updated_at": now}},
        )
        return result.modified_count

    async def upsert_published_note(
        self, user_email: str, playlist_id: str, version_id: str, data: DraftNoteUpdate
    ) -> DraftNote:
        now = datetime.now(timezone.utc)
        # Query for the note (same query as upsert_draft_note, no "published: True" filter)
        # This ensures we update the SAME record, not create a duplicate
        query = self._build_query(user_email, playlist_id, version_id)

        update_data = data.model_dump(exclude_none=True)
        set_on_insert = {
            "created_at": now,
            "user_email": user_email,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }

        existing = await self.draft_notes.find_one(query)
        if existing:
            # If existing note has unpublished changes (published=False or edited=True),
            # do not overwrite it with the published version from sync.
            # This preserves local edits when re-fetching published notes.
            if not existing.get("published", True) or existing.get("edited", False):
                existing["_id"] = str(existing["_id"])
                return DraftNote(**existing)

        update: dict[str, Any] = {
            "$set": {**update_data, "updated_at": now},
            "$setOnInsert": set_on_insert,
        }
        result = await self.draft_notes.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return DraftNote(**result)

    async def delete_draft_note(
        self, user_email: str, playlist_id: str, version_id: str
    ) -> bool:
        query = self._build_query(user_email, playlist_id, version_id)
        result = await self.draft_notes.delete_one(query)
        return result.deleted_count > 0

    async def get_playlist_metadata(
        self, playlist_id: str
    ) -> Optional[PlaylistMetadata]:
        query = {"playlist_id": playlist_id}
        doc = await self.playlist_metadata_collection.find_one(query)
        if doc:
            doc["_id"] = str(doc["_id"])
            return PlaylistMetadata(**doc)
        return None

    async def upsert_playlist_metadata(
        self, playlist_id: str, data: PlaylistMetadataUpdate
    ) -> PlaylistMetadata:
        query = {"playlist_id": playlist_id}
        update_fields = {k: v for k, v in data.model_dump().items() if v is not None}
        update: dict[str, Any] = {
            "$set": update_fields,
            "$setOnInsert": {"playlist_id": playlist_id},
        }
        result = await self.playlist_metadata_collection.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return PlaylistMetadata(**result)

    async def delete_playlist_metadata(self, playlist_id: str) -> bool:
        query = {"playlist_id": playlist_id}
        result = await self.playlist_metadata_collection.delete_one(query)
        return result.deleted_count > 0

    async def create_session(self, data: dict[str, Any]) -> Session:
        now = datetime.now(timezone.utc)
        doc = {
            "external_id": data.get("external_id"),
            "project_id": data["project_id"],
            "name": data.get("name"),
            "playlist_ids": list(data.get("playlist_ids") or []),
            "in_review_playlist_id": data.get("in_review_playlist_id"),
            "in_review_version_id": data.get("in_review_version_id"),
            "in_review_pinned": bool(data.get("in_review_pinned", False)),
            "meeting_id": data.get("meeting_id"),
            "platform": data.get("platform"),
            "vexa_meeting_id": data.get("vexa_meeting_id"),
            "transcription_paused": bool(data.get("transcription_paused", False)),
            "transcription_resumed_at": data.get("transcription_resumed_at"),
            "created_at": data.get("created_at") or now,
            "updated_at": data.get("updated_at") or now,
        }
        result = await self.sessions_collection.insert_one(doc)
        doc["_id"] = result.inserted_id
        return self._doc_to_session(doc)

    async def get_session(self, session_id: str) -> Optional[Session]:
        if not ObjectId.is_valid(session_id):
            return None
        doc = await self.sessions_collection.find_one({"_id": ObjectId(session_id)})
        if doc is None:
            return None
        return self._doc_to_session(doc)

    async def get_sessions_for_project(self, project_id: str) -> list[Session]:
        cursor = self.sessions_collection.find({"project_id": project_id}).sort(
            "_id", 1
        )
        results = []
        async for doc in cursor:
            results.append(self._doc_to_session(doc))
        return results

    async def get_session_by_external_id(self, external_id: str) -> Optional[Session]:
        doc = await self.sessions_collection.find_one({"external_id": external_id})
        if doc is None:
            return None
        return self._doc_to_session(doc)

    async def get_session_by_meeting_id(self, meeting_id: str) -> Optional[Session]:
        doc = await self.sessions_collection.find_one({"meeting_id": meeting_id})
        if doc is None:
            return None
        return self._doc_to_session(doc)

    async def get_implicit_session_for_playlist(
        self, project_id: str, playlist_id: str
    ) -> Optional[Session]:
        doc = await self.sessions_collection.find_one(
            {
                "project_id": project_id,
                "external_id": None,
                "playlist_ids": [playlist_id],
            }
        )
        if doc is None:
            return None
        return self._doc_to_session(doc)

    async def get_sessions_containing_playlist(self, playlist_id: str) -> list[Session]:
        cursor = self.sessions_collection.find({"playlist_ids": playlist_id}).sort(
            "_id", 1
        )
        results = []
        async for doc in cursor:
            results.append(self._doc_to_session(doc))
        return results

    async def update_session(
        self,
        session_id: str,
        update_fields: dict[str, Any],
        unset_fields: Optional[dict[str, Any]] = None,
    ) -> Optional[Session]:
        if not ObjectId.is_valid(session_id):
            return None
        update: dict[str, Any] = {
            "$set": {
                **update_fields,
                "updated_at": datetime.now(timezone.utc),
            }
        }
        if unset_fields:
            update["$unset"] = unset_fields
        doc = await self.sessions_collection.find_one_and_update(
            {"_id": ObjectId(session_id)},
            update,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return None
        return self._doc_to_session(doc)

    async def upsert_segment(
        self,
        playlist_id: str,
        version_id: str,
        segment_id: str,
        data: StoredSegmentCreate,
        speaker_renames: Optional[list[SpeakerRename]] = None,
    ) -> tuple[StoredSegment, bool]:
        """Create or update a segment. Returns (segment, is_new)."""
        now = datetime.now(timezone.utc)
        query = {
            "segment_id": segment_id,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }

        existing = await self.segments_collection.find_one(query)
        is_new = existing is None

        # `segment_id` is already in `data.model_dump()` — MongoDB rejects an
        # update that lists the same field in both `$set` and `$setOnInsert`.
        # `playlist_id`/`version_id` stay in `$setOnInsert` because they aren't
        # part of `StoredSegmentCreate` (they come from the enclosing context).
        fields = data.model_dump()
        # A user edit outranks the transcriber: a refinement of an edited
        # segment updates the stored original (what revert restores) instead
        # of overwriting the user's text and speaker.
        raw_speaker = fields.get("speaker")
        rule = next(
            (
                r
                for r in speaker_renames or []
                if raw_speaker and r.original == raw_speaker
            ),
            None,
        )
        if existing is not None and existing.get("edited_at") is not None:
            fields["original"] = {
                "text": fields.pop("text"),
                "speaker": fields.pop("speaker"),
            }
            # Follow the rule if the transcriber re-attributes the segment.
            if rule is not None and existing.get("speaker_source") == "rule":
                fields["speaker"] = rule.name
        elif rule is not None and (existing or {}).get("speaker_source") != "exempt":
            # A session rename rule covers this speaker: store the chosen name
            # and keep the transcriber's attribution as the original.
            fields["original"] = {"text": fields["text"], "speaker": raw_speaker}
            fields["speaker"] = rule.name
            fields["edited_at"] = now
            fields["edited_by"] = rule.created_by
            fields["speaker_source"] = "rule"

        update: dict[str, Any] = {
            "$set": {
                **fields,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
                "playlist_id": playlist_id,
                "version_id": version_id,
            },
        }

        result = await self.segments_collection.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return StoredSegment(**result), is_new

    async def edit_segment(
        self,
        playlist_id: str,
        version_id: str,
        segment_id: str,
        edited_by: str,
        text: Optional[str] = None,
        speaker: Optional[str] = None,
    ) -> Optional[StoredSegment]:
        """Apply a user edit, keeping the transcriber's original for revert."""
        query = {
            "segment_id": segment_id,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }
        existing = await self.segments_collection.find_one(query)
        if existing is None:
            return None

        already_edited = existing.get("edited_at") is not None
        original = (
            existing.get("original") or {}
            if already_edited
            else {"text": existing.get("text"), "speaker": existing.get("speaker")}
        )
        new_text = existing.get("text") if text is None else text
        new_speaker = existing.get("speaker") if speaker is None else speaker

        # Editing a segment back to the transcriber's values is a revert.
        if new_text == original.get("text") and new_speaker == original.get("speaker"):
            return await self.revert_segment(playlist_id, version_id, segment_id)

        now = datetime.now(timezone.utc)
        update: dict[str, Any] = {
            "$set": {
                "text": new_text,
                "speaker": new_speaker,
                "original": original,
                "edited_at": now,
                "edited_by": edited_by,
                "updated_at": now,
            }
        }
        # A speaker set by hand is the user's call from here on: speaker
        # rename rules leave it alone.
        if (
            new_speaker != existing.get("speaker")
            and existing.get("speaker_source") == "rule"
        ):
            update["$unset"] = {"speaker_source": ""}
        result = await self.segments_collection.find_one_and_update(
            query, update, return_document=ReturnDocument.AFTER
        )
        if result is None:
            return None
        result["_id"] = str(result["_id"])
        return StoredSegment(**result)

    async def revert_segment(
        self, playlist_id: str, version_id: str, segment_id: str
    ) -> Optional[StoredSegment]:
        """Restore a segment's original text and speaker."""
        query = {
            "segment_id": segment_id,
            "playlist_id": playlist_id,
            "version_id": version_id,
        }
        existing = await self.segments_collection.find_one(query)
        if existing is None:
            return None
        if existing.get("edited_at") is None:
            existing["_id"] = str(existing["_id"])
            return StoredSegment(**existing)

        original = existing.get("original") or {}
        restored: dict[str, Any] = {
            "text": original.get("text"),
            "speaker": original.get("speaker"),
            "updated_at": datetime.now(timezone.utc),
        }
        # Reverting a rule-renamed segment is a deliberate exception to the
        # rule, so the rule must not rename it again on the next tick.
        if existing.get("speaker_source") == "rule":
            restored["speaker_source"] = "exempt"
        result = await self.segments_collection.find_one_and_update(
            query,
            {
                "$set": restored,
                "$unset": {
                    "original": "",
                    "edited_at": "",
                    "edited_by": "",
                },
            },
            return_document=ReturnDocument.AFTER,
        )
        if result is None:
            return None
        result["_id"] = str(result["_id"])
        return StoredSegment(**result)

    async def rename_speaker(
        self,
        playlist_ids: list[str],
        original: str,
        name: str,
        edited_by: str,
    ) -> int:
        """Rename a speaker on stored segments in these playlists."""
        now = datetime.now(timezone.utc)
        cursor = self.segments_collection.find(
            {
                "playlist_id": {"$in": playlist_ids},
                "$or": [{"speaker": original}, {"original.speaker": original}],
            }
        )
        operations = []
        async for doc in cursor:
            update = TranscriptionProviderBase.speaker_rename_update(
                doc, original, name, edited_by, now
            )
            if update is not None:
                operations.append(UpdateOne({"_id": doc["_id"]}, update))
        if operations:
            await self.segments_collection.bulk_write(operations, ordered=False)
        return len(operations)

    async def get_segments_for_version(
        self, playlist_id: str, version_id: str
    ) -> list[StoredSegment]:
        """Get all segments for a version, ordered by start time."""
        query = {"playlist_id": playlist_id, "version_id": version_id}
        cursor = self.segments_collection.find(query).sort("absolute_start_time", 1)
        results = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(StoredSegment(**doc))
        return results

    async def get_user_settings(self, user_email: str) -> Optional[UserSettings]:
        """Get user settings by email."""
        query = {"user_email": user_email}
        doc = await self.user_settings_collection.find_one(query)
        if doc:
            doc["_id"] = str(doc["_id"])
            return UserSettings(**doc)
        return None

    async def upsert_user_settings(
        self, user_email: str, data: UserSettingsUpdate
    ) -> UserSettings:
        """Create or update user settings."""
        now = datetime.now(timezone.utc)
        query = {"user_email": user_email}
        update_fields = {
            k: v
            for k, v in data.model_dump(exclude_unset=True).items()
            if v is not None
        }
        defaults = {
            "note_prompt": "",
            "regenerate_on_version_change": False,
            "regenerate_on_transcript_update": False,
            "sync_prodtrack_tab_on_version_change": True,
            "prodtrack_page_type": "version",
            "transcription_language": "en",
            "meeting_mode": "",
            "recording_folder": "",
        }
        set_on_insert = {
            "created_at": now,
            "user_email": user_email,
        }
        for key, value in defaults.items():
            if key not in update_fields:
                set_on_insert[key] = value
        update: dict[str, Any] = {
            "$set": {**update_fields, "updated_at": now},
            "$setOnInsert": set_on_insert,
        }
        result = await self.user_settings_collection.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return UserSettings(**result)

    async def delete_user_settings(self, user_email: str) -> bool:
        """Delete user settings. Returns True if deleted."""
        query = {"user_email": user_email}
        result = await self.user_settings_collection.delete_one(query)
        return result.deleted_count > 0

    async def get_project_glossary(self, project_id: str) -> Optional[ProjectGlossary]:
        """Get the glossary for a project by id."""
        doc = await self.project_glossaries_collection.find_one(
            {"project_id": project_id}
        )
        if doc:
            doc["_id"] = str(doc["_id"])
            return ProjectGlossary(**doc)
        return None

    async def upsert_project_glossary(
        self, project_id: str, data: ProjectGlossaryUpdate
    ) -> ProjectGlossary:
        """Create or update the glossary for a project."""
        now = datetime.now(timezone.utc)
        update: dict[str, Any] = {
            "$set": {"content": data.content, "updated_at": now},
            "$setOnInsert": {"project_id": project_id, "created_at": now},
        }
        result = await self.project_glossaries_collection.find_one_and_update(
            {"project_id": project_id},
            update,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        result["_id"] = str(result["_id"])
        return ProjectGlossary(**result)

    async def get_published_transcript(
        self, playlist_id: str, version_id: str, meeting_id: str
    ) -> Optional[PublishedTranscript]:
        """Fetch the bookkeeping row for a previously published transcript."""
        query = {
            "playlist_id": playlist_id,
            "version_id": version_id,
            "meeting_id": meeting_id,
        }
        doc = await self.published_transcripts_collection.find_one(query)
        if doc:
            doc["_id"] = str(doc["_id"])
            return PublishedTranscript(**doc)
        return None

    async def get_published_transcripts_for_playlist(
        self, playlist_id: str
    ) -> list[PublishedTranscript]:
        """Fetch every bookkeeping row for transcripts published on a playlist."""
        cursor = self.published_transcripts_collection.find(
            {"playlist_id": playlist_id}
        )
        results: list[PublishedTranscript] = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(PublishedTranscript(**doc))
        return results

    async def upsert_published_transcript(
        self, data: PublishedTranscriptUpdate
    ) -> PublishedTranscript:
        """Insert or overwrite the bookkeeping row for a published transcript."""
        now = datetime.now(timezone.utc)
        query = {
            "playlist_id": data.playlist_id,
            "version_id": data.version_id,
            "meeting_id": data.meeting_id,
        }
        # Composite key only on insert; mutable fields go in $set.
        payload = data.model_dump()
        set_on_insert = {
            "playlist_id": payload.pop("playlist_id"),
            "version_id": payload.pop("version_id"),
            "meeting_id": payload.pop("meeting_id"),
            "created_at": now,
        }
        update: dict[str, Any] = {
            "$set": {**payload, "updated_at": now},
            "$setOnInsert": set_on_insert,
        }
        result = await self.published_transcripts_collection.find_one_and_update(
            query, update, upsert=True, return_document=ReturnDocument.AFTER
        )
        result["_id"] = str(result["_id"])
        return PublishedTranscript(**result)

    async def create_recording_session(self, data: dict[str, Any]) -> RecordingSession:
        now = datetime.now(timezone.utc)
        doc = {**data, "created_at": now, "updated_at": now}
        result = await self.recording_sessions_collection.insert_one(doc)
        doc["_id"] = result.inserted_id
        return self._doc_to_recording_session(doc)

    async def get_recording_session(
        self, recording_id: str
    ) -> Optional[RecordingSession]:
        if not ObjectId.is_valid(recording_id):
            return None
        doc = await self.recording_sessions_collection.find_one(
            {"_id": ObjectId(recording_id)}
        )
        if doc is None:
            return None
        return self._doc_to_recording_session(doc)

    async def get_recording_sessions_for_session(
        self, session_id: str, states: Optional[list[str]] = None
    ) -> list[RecordingSession]:
        query: dict[str, Any] = {"session_id": session_id}
        if states is not None:
            query["state"] = {"$in": states}
        cursor = self.recording_sessions_collection.find(query).sort("_id", 1)
        results = []
        async for doc in cursor:
            results.append(self._doc_to_recording_session(doc))
        return results

    async def _update_recording_session(
        self, recording_id: str, update: dict[str, Any]
    ) -> Optional[RecordingSession]:
        if not ObjectId.is_valid(recording_id):
            return None
        update.setdefault("$set", {})["updated_at"] = datetime.now(timezone.utc)
        doc = await self.recording_sessions_collection.find_one_and_update(
            {"_id": ObjectId(recording_id)},
            update,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return None
        return self._doc_to_recording_session(doc)

    async def update_recording_session(
        self, recording_id: str, update_fields: dict[str, Any]
    ) -> Optional[RecordingSession]:
        return await self._update_recording_session(
            recording_id, {"$set": dict(update_fields)}
        )

    async def update_recording_sessions_in_state(
        self, state: str, update_fields: dict[str, Any]
    ) -> int:
        result = await self.recording_sessions_collection.update_many(
            {"state": state},
            {"$set": {**update_fields, "updated_at": datetime.now(timezone.utc)}},
        )
        return result.modified_count

    async def append_recording_event(
        self, recording_id: str, event: dict[str, Any]
    ) -> Optional[RecordingSession]:
        return await self._update_recording_session(
            recording_id, {"$push": {"events": event}}
        )

    async def get_qc_checks(self, user_email: str) -> list[NoteQCCheck]:
        query = {"user_email": user_email}
        cursor = self.qc_checks_collection.find(query)
        results: list[NoteQCCheck] = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(NoteQCCheck(**doc))
        if results:
            return sorted(results, key=lambda c: (c.name.lower(), c.id))
        now = datetime.now(timezone.utc)
        default = DEFAULT_ACTION_ITEM_CHECK
        await self.qc_checks_collection.find_one_and_update(
            {"user_email": user_email, "name": default.name},
            {
                "$setOnInsert": {
                    "user_email": user_email,
                    "name": default.name,
                    "prompt": default.prompt,
                    "severity": default.severity,
                    "enabled": default.enabled,
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        cursor = self.qc_checks_collection.find(query)
        results = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            results.append(NoteQCCheck(**doc))
        return sorted(results, key=lambda c: (c.name.lower(), c.id))

    async def create_qc_check(
        self, user_email: str, data: NoteQCCheckCreate
    ) -> NoteQCCheck:
        now = datetime.now(timezone.utc)
        doc: dict[str, Any] = {
            "user_email": user_email,
            "name": data.name,
            "prompt": data.prompt,
            "severity": data.severity,
            "enabled": data.enabled,
            "created_at": now,
            "updated_at": now,
        }
        insert = await self.qc_checks_collection.insert_one(doc)
        stored = await self.qc_checks_collection.find_one({"_id": insert.inserted_id})
        assert stored is not None
        stored["_id"] = str(stored["_id"])
        return NoteQCCheck(**stored)

    async def update_qc_check(
        self, user_email: str, check_id: str, data: NoteQCCheckUpdate
    ) -> Optional[NoteQCCheck]:
        try:
            oid = ObjectId(check_id)
        except Exception:
            return None
        update_fields = {
            k: v
            for k, v in data.model_dump(exclude_unset=True).items()
            if v is not None
        }
        if not update_fields:
            doc = await self.qc_checks_collection.find_one(
                {"_id": oid, "user_email": user_email}
            )
        else:
            update_fields["updated_at"] = datetime.now(timezone.utc)
            doc = await self.qc_checks_collection.find_one_and_update(
                {"_id": oid, "user_email": user_email},
                {"$set": update_fields},
                return_document=ReturnDocument.AFTER,
            )
        if not doc:
            return None
        doc["_id"] = str(doc["_id"])
        return NoteQCCheck(**doc)

    async def delete_qc_check(self, user_email: str, check_id: str) -> bool:
        try:
            oid = ObjectId(check_id)
        except Exception:
            return False
        result = await self.qc_checks_collection.delete_one(
            {"_id": oid, "user_email": user_email}
        )
        return result.deleted_count > 0
