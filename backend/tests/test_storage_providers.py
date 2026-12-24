"""Tests for Storage Providers."""

from datetime import datetime, timezone
from unittest import mock

import pytest

from dna.models.draft_note import DraftNoteUpdate
from dna.models.playlist_metadata import PlaylistMetadataUpdate
from dna.models.published_transcript import (
    PublishedTranscript,
    PublishedTranscriptUpdate,
)
from dna.models.stored_segment import StoredSegmentCreate
from dna.storage_providers.mongodb import MongoDBStorageProvider
from dna.storage_providers.storage_provider_base import (
    StorageProviderBase,
    get_storage_provider,
)


def _transcript_update() -> PublishedTranscriptUpdate:
    return PublishedTranscriptUpdate(
        playlist_id="42",
        version_id="7",
        meeting_id="meet-abc",
        entity_type="CustomEntity01",
        entity_id="9001",
        author_email="user@test.com",
        body_hash="deadbeef",
        segments_count=12,
    )


class TestStorageProviderBase:
    """Tests for StorageProviderBase class."""

    @pytest.mark.asyncio
    async def test_get_draft_notes_for_version_raises_not_implemented(self):
        """Test that get_draft_notes_for_version raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_draft_notes_for_version(1, 1)

    @pytest.mark.asyncio
    async def test_get_draft_note_raises_not_implemented(self):
        """Test that get_draft_note raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_draft_note("user@test.com", 1, 1)

    @pytest.mark.asyncio
    async def test_upsert_draft_note_raises_not_implemented(self):
        """Test that upsert_draft_note raises NotImplementedError."""
        provider = StorageProviderBase()
        data = DraftNoteUpdate(content="test")
        with pytest.raises(NotImplementedError):
            await provider.upsert_draft_note("user@test.com", 1, 1, data)

    @pytest.mark.asyncio
    async def test_delete_draft_note_raises_not_implemented(self):
        """Test that delete_draft_note raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.delete_draft_note("user@test.com", 1, 1)

    @pytest.mark.asyncio
    async def test_get_playlist_metadata_raises_not_implemented(self):
        """Test that get_playlist_metadata raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_playlist_metadata(1)

    @pytest.mark.asyncio
    async def test_session_methods_raise_not_implemented(self):
        """DNA session abstract methods raise NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_session_by_meeting_id("meeting-123")
        with pytest.raises(NotImplementedError):
            await provider.create_session({"project_id": "124"})
        with pytest.raises(NotImplementedError):
            await provider.get_session("abc")
        with pytest.raises(NotImplementedError):
            await provider.get_sessions_for_project("124")
        with pytest.raises(NotImplementedError):
            await provider.get_session_by_external_id("ext")
        with pytest.raises(NotImplementedError):
            await provider.get_implicit_session_for_playlist("124", "45")
        with pytest.raises(NotImplementedError):
            await provider.get_sessions_containing_playlist("45")
        with pytest.raises(NotImplementedError):
            await provider.update_session("abc", {})

    @pytest.mark.asyncio
    async def test_upsert_playlist_metadata_raises_not_implemented(self):
        """Test that upsert_playlist_metadata raises NotImplementedError."""
        provider = StorageProviderBase()
        data = PlaylistMetadataUpdate(has_scratch=True)
        with pytest.raises(NotImplementedError):
            await provider.upsert_playlist_metadata(1, data)

    @pytest.mark.asyncio
    async def test_delete_playlist_metadata_raises_not_implemented(self):
        """Test that delete_playlist_metadata raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.delete_playlist_metadata(1)

    @pytest.mark.asyncio
    async def test_upsert_segment_raises_not_implemented(self):
        """Test that upsert_segment raises NotImplementedError."""
        provider = StorageProviderBase()
        data = StoredSegmentCreate(
            segment_id="seg-1",
            text="Hello",
            speaker="John",
            absolute_start_time="2024-01-01T00:00:00Z",
            absolute_end_time="2024-01-01T00:00:01Z",
        )
        with pytest.raises(NotImplementedError):
            await provider.upsert_segment(1, 1, "seg-1", data)

    @pytest.mark.asyncio
    async def test_get_segments_for_version_raises_not_implemented(self):
        """Test that get_segments_for_version raises NotImplementedError."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_segments_for_version(1, 1)

    @pytest.mark.asyncio
    async def test_get_published_transcript_raises_not_implemented(self):
        """Base class should not try to talk to any backing store."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_published_transcript(1, 1, "meet-1")

    @pytest.mark.asyncio
    async def test_upsert_published_transcript_raises_not_implemented(self):
        """Abstract upsert must bubble up unless a subclass overrides."""
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.upsert_published_transcript(_transcript_update())

    @pytest.mark.asyncio
    async def test_get_qc_checks_raises_not_implemented(self):
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_qc_checks("a@b.com")

    @pytest.mark.asyncio
    async def test_create_qc_check_raises_not_implemented(self):
        from dna.models.qc_check import NoteQCCheckCreate

        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.create_qc_check(
                "a@b.com",
                NoteQCCheckCreate(name="n", prompt="p", severity="warning"),
            )

    @pytest.mark.asyncio
    async def test_update_qc_check_raises_not_implemented(self):
        from dna.models.qc_check import NoteQCCheckUpdate

        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.update_qc_check("a@b.com", "id", NoteQCCheckUpdate(name="x"))

    @pytest.mark.asyncio
    async def test_delete_qc_check_raises_not_implemented(self):
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.delete_qc_check("a@b.com", "id")


class TestGetStorageProvider:
    """Tests for get_storage_provider factory function."""

    def test_returns_mongodb_provider_by_default(self):
        """Test that factory returns MongoDBStorageProvider by default."""
        with mock.patch.dict("os.environ", {}, clear=True):
            provider = get_storage_provider()
            assert isinstance(provider, MongoDBStorageProvider)

    def test_returns_mongodb_provider_when_configured(self):
        """Test that factory returns MongoDBStorageProvider when configured."""
        with mock.patch.dict("os.environ", {"STORAGE_PROVIDER": "mongodb"}):
            provider = get_storage_provider()
            assert isinstance(provider, MongoDBStorageProvider)

    def test_raises_error_for_unknown_provider(self):
        """Test that factory raises ValueError for unknown provider."""
        with mock.patch.dict("os.environ", {"STORAGE_PROVIDER": "unknown"}):
            with pytest.raises(ValueError, match="Unknown storage provider"):
                get_storage_provider()


class TestMongoDBStorageProvider:
    """Tests for MongoDBStorageProvider class."""

    @pytest.fixture
    def provider(self):
        """Create a MongoDBStorageProvider with mocked client."""
        with mock.patch.dict(
            "os.environ", {"MONGODB_URL": "mongodb://localhost:27017"}
        ):
            p = MongoDBStorageProvider()
            yield p

    def test_init(self, provider):
        """Test initialization."""
        assert provider._client is None

    def test_client_creates_client_on_first_access(self, provider):
        """Test that client is created on first access."""
        with mock.patch(
            "dna.storage_providers.mongodb.AsyncMongoClient"
        ) as mock_client_class:
            mock_client_instance = mock.MagicMock()
            mock_client_class.return_value = mock_client_instance

            client = provider.client

            assert client is mock_client_instance
            mock_client_class.assert_called_once()

    def test_client_returns_same_instance(self, provider):
        """Test that same client is returned."""
        mock_client = mock.MagicMock()
        provider._client = mock_client

        assert provider.client is mock_client

    def test_db_property(self, provider):
        """Test db property returns dna database."""
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        provider._client = mock_client

        assert provider.db is mock_db

    def test_draft_notes_property(self, provider):
        """Test draft_notes property returns collection."""
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_collection = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        assert provider.draft_notes is mock_collection

    def test_playlist_metadata_collection_property(self, provider):
        """Test playlist_metadata_collection property returns collection."""
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_collection = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        assert provider.playlist_metadata_collection is mock_collection

    def test_segments_collection_property(self, provider):
        """Test segments_collection property returns collection."""
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_collection = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.segments = mock_collection
        provider._client = mock_client

        assert provider.segments_collection is mock_collection

    def test_build_query(self, provider):
        """Test _build_query builds correct query."""
        query = provider._build_query("user@test.com", "1", "2")

        assert query == {
            "user_email": "user@test.com",
            "playlist_id": "1",
            "version_id": "2",
        }

    @pytest.mark.asyncio
    async def test_get_draft_notes_for_version(self, provider):
        """Test getting all draft notes for a version."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        docs = [
            {
                "_id": "abc123",
                "user_email": "user1@test.com",
                "playlist_id": "1",
                "version_id": "2",
                "content": "Note 1",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "def456",
                "user_email": "user2@test.com",
                "playlist_id": "1",
                "version_id": "2",
                "content": "Note 2",
                "created_at": now,
                "updated_at": now,
            },
        ]

        async def async_generator():
            for doc in docs:
                yield doc

        mock_cursor = mock.MagicMock()
        mock_cursor.__aiter__ = lambda self: async_generator()
        mock_collection.find.return_value = mock_cursor

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        result = await provider.get_draft_notes_for_version("1", "2")

        assert len(result) == 2
        assert result[0].content == "Note 1"
        assert result[1].content == "Note 2"
        mock_collection.find.assert_called_once_with(
            {"playlist_id": "1", "version_id": "2"}
        )

    @pytest.mark.asyncio
    async def test_get_draft_note_found(self, provider):
        """Test getting a draft note when found."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        doc = {
            "_id": "abc123",
            "user_email": "user@test.com",
            "playlist_id": "1",
            "version_id": "2",
            "content": "Test content",
            "created_at": now,
            "updated_at": now,
        }

        mock_collection.find_one = mock.AsyncMock(return_value=doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        result = await provider.get_draft_note("user@test.com", 1, 2)

        assert result is not None
        assert result.content == "Test content"
        assert result.id == "abc123"

    @pytest.mark.asyncio
    async def test_get_draft_note_not_found(self, provider):
        """Test getting a draft note when not found."""
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=None)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        result = await provider.get_draft_note("user@test.com", 1, 2)

        assert result is None

    @pytest.mark.asyncio
    async def test_upsert_draft_note(self, provider):
        """Test upserting a draft note."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        result_doc = {
            "_id": "abc123",
            "user_email": "user@test.com",
            "playlist_id": "1",
            "version_id": "2",
            "content": "Updated content",
            "created_at": now,
            "updated_at": now,
        }

        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        data = DraftNoteUpdate(content="Updated content")
        result = await provider.upsert_draft_note("user@test.com", 1, 2, data)

        assert result.content == "Updated content"
        mock_collection.find_one_and_update.assert_called_once()

    @pytest.mark.asyncio
    async def test_upsert_draft_note_preserves_existing_fields(self, provider):
        """Test upserting a draft note preserves existing fields like published_note_id."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        # Setup existing document with published_note_id
        result_doc = {
            "_id": "abc123",
            "user_email": "user@test.com",
            "playlist_id": "1",
            "version_id": "2",
            "content": "New content",
            "published": False,
            "published_note_id": "500",  # Should be preserved
            "created_at": now,
            "updated_at": now,
        }

        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        # Update only content
        data = DraftNoteUpdate(content="New content")
        result = await provider.upsert_draft_note("user@test.com", 1, 2, data)

        # Verify returned object has the field
        assert result.content == "New content"
        assert result.published is False
        assert result.published_note_id == "500"

        # Verify the update call used $set correctly (partial update)
        mock_collection.find_one_and_update.assert_called_once()
        call_args = mock_collection.find_one_and_update.call_args
        update_op = call_args[0][1]
        assert "$set" in update_op
        assert "content" in update_op["$set"]
        assert "published" in update_op["$set"]  # Defaults to False if missing
        assert (
            "published_note_id" not in update_op["$set"]
        )  # Should NOT be in $set if not in data

    @pytest.mark.asyncio
    async def test_delete_draft_note_success(self, provider):
        """Test deleting a draft note successfully."""
        mock_collection = mock.MagicMock()
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 1
        mock_collection.delete_one = mock.AsyncMock(return_value=mock_result)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        result = await provider.delete_draft_note("user@test.com", 1, 2)

        assert result is True

    @pytest.mark.asyncio
    async def test_delete_draft_note_not_found(self, provider):
        """Test deleting a draft note that doesn't exist."""
        mock_collection = mock.MagicMock()
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 0
        mock_collection.delete_one = mock.AsyncMock(return_value=mock_result)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.draft_notes = mock_collection
        provider._client = mock_client

        result = await provider.delete_draft_note("user@test.com", 1, 2)

        assert result is False

    @pytest.mark.asyncio
    async def test_get_playlist_metadata_found(self, provider):
        """Test getting playlist metadata when found."""
        mock_collection = mock.MagicMock()

        doc = {
            "_id": "abc123",
            "playlist_id": "1",
            "has_scratch": True,
        }

        mock_collection.find_one = mock.AsyncMock(return_value=doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        result = await provider.get_playlist_metadata(1)

        assert result is not None
        assert result.has_scratch is True

    @pytest.mark.asyncio
    async def test_get_playlist_metadata_not_found(self, provider):
        """Test getting playlist metadata when not found."""
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=None)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        result = await provider.get_playlist_metadata(999)

        assert result is None

    @pytest.mark.asyncio
    async def test_get_session_by_meeting_id_found(self, provider):
        """Meeting lookup resolves the owning DNA session."""
        from bson import ObjectId

        mock_collection = mock.MagicMock()
        doc = {
            "_id": ObjectId(),
            "project_id": "124",
            "playlist_ids": ["1"],
            "meeting_id": "abc-123",
            "platform": "google_meet",
        }
        mock_collection.find_one = mock.AsyncMock(return_value=doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        result = await provider.get_session_by_meeting_id("abc-123")

        assert result is not None
        assert result.meeting_id == "abc-123"
        assert result.playlist_ids == ["1"]

    @pytest.mark.asyncio
    async def test_get_session_by_meeting_id_not_found(self, provider):
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=None)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        result = await provider.get_session_by_meeting_id("unknown")

        assert result is None

    @pytest.mark.asyncio
    async def test_create_and_update_session(self, provider):
        from bson import ObjectId

        mock_collection = mock.MagicMock()
        inserted_id = ObjectId()
        insert_result = mock.MagicMock()
        insert_result.inserted_id = inserted_id
        mock_collection.insert_one = mock.AsyncMock(return_value=insert_result)

        updated_doc = {
            "_id": inserted_id,
            "project_id": "124",
            "playlist_ids": ["45"],
            "name": "Morning",
            "meeting_id": "abc-123",
            "platform": "google_meet",
            "in_review_pinned": False,
            "transcription_paused": False,
        }
        mock_collection.find_one_and_update = mock.AsyncMock(return_value=updated_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        created = await provider.create_session(
            {
                "project_id": "124",
                "name": "Morning",
                "playlist_ids": ["45"],
            }
        )
        assert created.project_id == "124"
        assert created.playlist_ids == ["45"]

        updated = await provider.update_session(
            str(inserted_id),
            {"meeting_id": "abc-123", "platform": "google_meet"},
        )
        assert updated.meeting_id == "abc-123"

    @pytest.mark.asyncio
    async def test_get_session_and_project_list(self, provider):
        from bson import ObjectId

        oid = ObjectId()
        doc = {
            "_id": oid,
            "project_id": "124",
            "external_id": "ext-1",
            "playlist_ids": ["45"],
            "name": "Morning",
        }
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=doc)

        async def async_docs():
            yield doc

        mock_cursor = mock.MagicMock()
        mock_cursor.sort.return_value = async_docs()
        mock_collection.find.return_value = mock_cursor

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        found = await provider.get_session(str(oid))
        assert found is not None
        assert found.external_id == "ext-1"

        assert await provider.get_session("not-an-oid") is None

        by_external = await provider.get_session_by_external_id("ext-1")
        assert by_external is not None
        assert by_external.project_id == "124"

        listed = await provider.get_sessions_for_project("124")
        assert len(listed) == 1
        assert listed[0].playlist_ids == ["45"]

    @pytest.mark.asyncio
    async def test_implicit_and_containing_playlist_lookups(self, provider):
        from bson import ObjectId

        doc = {
            "_id": ObjectId(),
            "project_id": "124",
            "external_id": None,
            "playlist_ids": ["45"],
            "name": "Playlist 45",
        }
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=doc)

        async def async_docs():
            yield doc

        mock_cursor = mock.MagicMock()
        mock_cursor.sort.return_value = async_docs()
        mock_collection.find.return_value = mock_cursor

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        implicit = await provider.get_implicit_session_for_playlist("124", "45")
        assert implicit is not None
        assert implicit.playlist_ids == ["45"]

        containing = await provider.get_sessions_containing_playlist("45")
        assert len(containing) == 1

    @pytest.mark.asyncio
    async def test_update_session_invalid_id_and_unset(self, provider):
        from bson import ObjectId

        mock_collection = mock.MagicMock()
        mock_collection.find_one_and_update = mock.AsyncMock(return_value=None)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.sessions = mock_collection
        provider._client = mock_client

        assert await provider.update_session("bad-id", {"name": "x"}) is None

        oid = ObjectId()
        mock_collection.find_one_and_update = mock.AsyncMock(
            return_value={
                "_id": oid,
                "project_id": "124",
                "playlist_ids": [],
                "transcription_resumed_at": None,
            }
        )
        updated = await provider.update_session(
            str(oid),
            {"transcription_paused": False},
            unset_fields={"transcription_resumed_at": ""},
        )
        assert updated is not None
        call_update = mock_collection.find_one_and_update.call_args[0][1]
        assert "$unset" in call_update

    @pytest.mark.asyncio
    async def test_upsert_playlist_metadata(self, provider):
        """Test upserting playlist-local metadata."""
        mock_collection = mock.MagicMock()

        result_doc = {
            "_id": "abc123",
            "playlist_id": "1",
            "has_scratch": True,
        }

        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        data = PlaylistMetadataUpdate(has_scratch=True)
        result = await provider.upsert_playlist_metadata(1, data)

        assert result.has_scratch is True
        mock_collection.find_one_and_update.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_playlist_metadata_success(self, provider):
        """Test deleting playlist metadata successfully."""
        mock_collection = mock.MagicMock()
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 1
        mock_collection.delete_one = mock.AsyncMock(return_value=mock_result)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        result = await provider.delete_playlist_metadata(1)

        assert result is True

    @pytest.mark.asyncio
    async def test_delete_playlist_metadata_not_found(self, provider):
        """Test deleting playlist metadata that doesn't exist."""
        mock_collection = mock.MagicMock()
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 0
        mock_collection.delete_one = mock.AsyncMock(return_value=mock_result)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.playlist_metadata = mock_collection
        provider._client = mock_client

        result = await provider.delete_playlist_metadata(999)

        assert result is False

    @pytest.mark.asyncio
    async def test_upsert_segment_new(self, provider):
        """Test upserting a new segment."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        result_doc = {
            "_id": "abc123",
            "segment_id": "seg-1",
            "playlist_id": "1",
            "version_id": "2",
            "text": "Hello",
            "speaker": "John",
            "absolute_start_time": "2024-01-01T00:00:00Z",
            "absolute_end_time": "2024-01-01T00:00:01Z",
            "created_at": now,
            "updated_at": now,
        }

        mock_collection.find_one = mock.AsyncMock(return_value=None)
        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.segments = mock_collection
        provider._client = mock_client

        data = StoredSegmentCreate(
            segment_id="seg-1",
            text="Hello",
            speaker="John",
            absolute_start_time="2024-01-01T00:00:00Z",
            absolute_end_time="2024-01-01T00:00:01Z",
        )
        result, is_new = await provider.upsert_segment(1, 2, "seg-1", data)

        assert is_new is True
        assert result.text == "Hello"

    @pytest.mark.asyncio
    async def test_upsert_segment_existing(self, provider):
        """Test upserting an existing segment."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        existing_doc = {
            "_id": "abc123",
            "segment_id": "seg-1",
            "playlist_id": "1",
            "version_id": "2",
            "text": "Old text",
        }
        result_doc = {
            "_id": "abc123",
            "segment_id": "seg-1",
            "playlist_id": "1",
            "version_id": "2",
            "text": "Updated text",
            "speaker": "John",
            "absolute_start_time": "2024-01-01T00:00:00Z",
            "absolute_end_time": "2024-01-01T00:00:01Z",
            "created_at": now,
            "updated_at": now,
        }

        mock_collection.find_one = mock.AsyncMock(return_value=existing_doc)
        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.segments = mock_collection
        provider._client = mock_client

        data = StoredSegmentCreate(
            segment_id="seg-1",
            text="Updated text",
            speaker="John",
            absolute_start_time="2024-01-01T00:00:00Z",
            absolute_end_time="2024-01-01T00:00:01Z",
        )
        result, is_new = await provider.upsert_segment(1, 2, "seg-1", data)

        assert is_new is False
        assert result.text == "Updated text"

    @pytest.mark.asyncio
    async def test_get_segments_for_version(self, provider):
        """Test getting all segments for a version."""
        mock_collection = mock.MagicMock()

        now = datetime.now(timezone.utc)
        docs = [
            {
                "_id": "abc123",
                "segment_id": "seg-1",
                "playlist_id": "1",
                "version_id": "2",
                "text": "Hello",
                "speaker": "John",
                "absolute_start_time": "2024-01-01T00:00:00Z",
                "absolute_end_time": "2024-01-01T00:00:01Z",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "def456",
                "segment_id": "seg-2",
                "playlist_id": "1",
                "version_id": "2",
                "text": "World",
                "speaker": "Jane",
                "absolute_start_time": "2024-01-01T00:00:01Z",
                "absolute_end_time": "2024-01-01T00:00:02Z",
                "created_at": now,
                "updated_at": now,
            },
        ]

        async def async_generator():
            for doc in docs:
                yield doc

        mock_cursor = mock.MagicMock()
        mock_cursor.sort = mock.MagicMock(return_value=mock_cursor)
        mock_cursor.__aiter__ = lambda self: async_generator()
        mock_collection.find.return_value = mock_cursor

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.segments = mock_collection
        provider._client = mock_client

        result = await provider.get_segments_for_version(1, 2)

        assert len(result) == 2
        assert result[0].text == "Hello"
        assert result[1].text == "World"
        mock_cursor.sort.assert_called_once_with("absolute_start_time", 1)

    @pytest.mark.asyncio
    async def test_published_transcripts_collection_property(self, provider):
        """published_transcripts maps to the dna.published_transcripts collection."""
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_collection = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.published_transcripts = mock_collection
        provider._client = mock_client

        assert provider.published_transcripts_collection is mock_collection

    @pytest.mark.asyncio
    async def test_get_published_transcript_found(self, provider):
        """When a matching (playlist, version, meeting) exists, return the full model."""
        mock_collection = mock.MagicMock()
        now = datetime.now(timezone.utc)
        doc = {
            "_id": "mongo-id-1",
            "playlist_id": "42",
            "version_id": "7",
            "meeting_id": "meet-abc",
            "entity_type": "CustomEntity01",
            "entity_id": "9001",
            "author_email": "user@test.com",
            "body_hash": "deadbeef",
            "segments_count": 12,
            "created_at": now,
            "updated_at": now,
        }
        mock_collection.find_one = mock.AsyncMock(return_value=doc)
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.published_transcripts = mock_collection
        provider._client = mock_client

        result = await provider.get_published_transcript("42", "7", "meet-abc")

        assert isinstance(result, PublishedTranscript)
        assert result.entity_id == "9001"
        mock_collection.find_one.assert_awaited_once_with(
            {"playlist_id": "42", "version_id": "7", "meeting_id": "meet-abc"}
        )

    @pytest.mark.asyncio
    async def test_get_published_transcript_missing_returns_none(self, provider):
        """Missing record returns None all the way up."""
        mock_collection = mock.MagicMock()
        mock_collection.find_one = mock.AsyncMock(return_value=None)
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.published_transcripts = mock_collection
        provider._client = mock_client

        result = await provider.get_published_transcript(1, 2, "nope")

        assert result is None

    @pytest.mark.asyncio
    async def test_upsert_published_transcript_upserts_by_composite_key(self, provider):
        """Upsert queries by (playlist, version, meeting) and returns the full model."""
        mock_collection = mock.MagicMock()
        now = datetime.now(timezone.utc)
        result_doc = {
            "_id": "mongo-id-2",
            "playlist_id": "42",
            "version_id": "7",
            "meeting_id": "meet-abc",
            "entity_type": "CustomEntity01",
            "entity_id": "9001",
            "author_email": "user@test.com",
            "body_hash": "deadbeef",
            "segments_count": 12,
            "created_at": now,
            "updated_at": now,
        }
        mock_collection.find_one_and_update = mock.AsyncMock(return_value=result_doc)
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.published_transcripts = mock_collection
        provider._client = mock_client

        result = await provider.upsert_published_transcript(_transcript_update())

        assert isinstance(result, PublishedTranscript)
        assert result.entity_id == "9001"

        call_args = mock_collection.find_one_and_update.call_args
        query = call_args[0][0]
        assert query == {
            "playlist_id": "42",
            "version_id": "7",
            "meeting_id": "meet-abc",
        }
        update = call_args[0][1]
        # Composite key only on $setOnInsert; $set must not duplicate the query fields.
        assert update["$set"]["body_hash"] == "deadbeef"
        assert update["$set"]["entity_id"] == "9001"
        assert "updated_at" in update["$set"]
        assert "playlist_id" not in update["$set"]
        assert "version_id" not in update["$set"]
        assert "meeting_id" not in update["$set"]
        assert update["$setOnInsert"]["playlist_id"] == "42"
        assert update["$setOnInsert"]["version_id"] == "7"
        assert update["$setOnInsert"]["meeting_id"] == "meet-abc"
        assert update["$setOnInsert"]["created_at"] is not None
        assert call_args[1]["upsert"] is True

    @pytest.mark.asyncio
    async def test_get_qc_checks_seeds_default_with_atomic_upsert(self, provider):
        """Empty QC list seeds one default via upsert (safe under concurrent get_qc_checks)."""
        from bson import ObjectId

        from dna.models.qc_check import DEFAULT_ACTION_ITEM_CHECK

        mock_qc = mock.MagicMock()
        now = datetime.now(timezone.utc)
        oid = ObjectId()
        seeded_doc = {
            "_id": oid,
            "user_email": "seed@test.com",
            "name": DEFAULT_ACTION_ITEM_CHECK.name,
            "prompt": DEFAULT_ACTION_ITEM_CHECK.prompt,
            "severity": DEFAULT_ACTION_ITEM_CHECK.severity,
            "enabled": DEFAULT_ACTION_ITEM_CHECK.enabled,
            "created_at": now,
            "updated_at": now,
        }

        find_phase = {"n": 0}

        async def docs_iter(docs):
            for d in docs:
                yield d

        def find_side_effect(_q):
            find_phase["n"] += 1
            mock_cursor = mock.MagicMock()
            batch = [] if find_phase["n"] == 1 else [seeded_doc]
            mock_cursor.__aiter__ = lambda *args, **kwargs: docs_iter(batch)
            return mock_cursor

        mock_qc.find.side_effect = find_side_effect
        mock_qc.find_one_and_update = mock.AsyncMock(return_value=seeded_doc)

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.qc_checks = mock_qc
        provider._client = mock_client

        result = await provider.get_qc_checks("seed@test.com")

        assert len(result) == 1
        assert result[0].name == DEFAULT_ACTION_ITEM_CHECK.name
        assert mock_qc.find.call_count == 2
        mock_qc.find_one_and_update.assert_called_once()
        flt, update = mock_qc.find_one_and_update.call_args[0]
        assert flt == {
            "user_email": "seed@test.com",
            "name": DEFAULT_ACTION_ITEM_CHECK.name,
        }
        assert "$setOnInsert" in update
        assert mock_qc.find_one_and_update.call_args[1].get("upsert") is True

    @pytest.mark.asyncio
    async def test_get_qc_checks_existing_skips_upsert(self, provider):
        from bson import ObjectId

        from dna.models.qc_check import NoteQCCheck

        now = datetime.now(timezone.utc)
        oid = ObjectId()
        existing = {
            "_id": oid,
            "user_email": "u@test.com",
            "name": "Custom",
            "prompt": "p",
            "severity": "warning",
            "enabled": True,
            "created_at": now,
            "updated_at": now,
        }

        async def one_doc():
            yield existing

        mock_qc = mock.MagicMock()
        mock_cursor = mock.MagicMock()
        mock_cursor.__aiter__ = lambda *a, **k: one_doc()
        mock_qc.find.return_value = mock_cursor

        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_client.dna = mock_db
        mock_db.qc_checks = mock_qc
        provider._client = mock_client

        result = await provider.get_qc_checks("u@test.com")

        assert len(result) == 1
        assert isinstance(result[0], NoteQCCheck)
        assert result[0].name == "Custom"
        mock_qc.find_one_and_update.assert_not_called()


class TestRecordingSessionStorage:
    """Recording session methods of the storage providers."""

    @pytest.fixture
    def provider(self):
        return MongoDBStorageProvider()

    @pytest.fixture
    def collection(self, provider):
        collection = mock.MagicMock()
        mock_client = mock.MagicMock()
        mock_client.dna.recording_sessions = collection
        provider._client = mock_client
        return collection

    @staticmethod
    def _doc(oid, **overrides):
        doc = {
            "_id": oid,
            "session_id": "507f1f77bcf86cd799439011",
            "source": "fake",
            "state": "recording",
            "t0": datetime(2026, 10, 14, 17, 0, 0),
            "started_by": "user@test.com",
            "clocks": {},
            "tracks": [],
            "parts": [],
            "events": [],
        }
        doc.update(overrides)
        return doc

    @pytest.mark.asyncio
    async def test_base_methods_raise_not_implemented(self):
        provider = StorageProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.create_recording_session({})
        with pytest.raises(NotImplementedError):
            await provider.get_recording_session("abc")
        with pytest.raises(NotImplementedError):
            await provider.get_recording_sessions_for_session("abc")
        with pytest.raises(NotImplementedError):
            await provider.update_recording_session("abc", {})
        with pytest.raises(NotImplementedError):
            await provider.append_recording_event("abc", {})

    @pytest.mark.asyncio
    async def test_create(self, provider, collection):
        from bson import ObjectId

        oid = ObjectId()
        collection.insert_one = mock.AsyncMock(
            return_value=mock.MagicMock(inserted_id=oid)
        )
        data = self._doc(oid)
        del data["_id"]

        created = await provider.create_recording_session(data)

        assert created.id == str(oid)
        assert created.state == "recording"
        stored = collection.insert_one.await_args.args[0]
        assert stored["created_at"] == stored["updated_at"]

    @pytest.mark.asyncio
    async def test_get(self, provider, collection):
        from bson import ObjectId

        oid = ObjectId()
        collection.find_one = mock.AsyncMock(return_value=self._doc(oid))

        found = await provider.get_recording_session(str(oid))

        assert found.id == str(oid)
        collection.find_one.assert_awaited_once_with({"_id": oid})

    @pytest.mark.asyncio
    async def test_get_missing_or_malformed_id(self, provider, collection):
        from bson import ObjectId

        collection.find_one = mock.AsyncMock(return_value=None)

        assert await provider.get_recording_session(str(ObjectId())) is None
        assert await provider.get_recording_session("not-an-id") is None
        assert await provider.update_recording_session("not-an-id", {}) is None

    @pytest.mark.asyncio
    async def test_list_for_session_filters_by_state(self, provider, collection):
        from bson import ObjectId

        doc = self._doc(ObjectId())

        async def docs():
            yield doc

        cursor = mock.MagicMock()
        cursor.sort.return_value = docs()
        collection.find.return_value = cursor

        everything = await provider.get_recording_sessions_for_session("s1")
        assert len(everything) == 1
        collection.find.assert_called_with({"session_id": "s1"})

        cursor.sort.return_value = docs()
        await provider.get_recording_sessions_for_session("s1", states=["recording"])
        collection.find.assert_called_with(
            {"session_id": "s1", "state": {"$in": ["recording"]}}
        )

    @pytest.mark.asyncio
    async def test_update_sets_fields(self, provider, collection):
        from bson import ObjectId

        oid = ObjectId()
        collection.find_one_and_update = mock.AsyncMock(
            return_value=self._doc(oid, state="awaiting_media", duration=12.0)
        )

        updated = await provider.update_recording_session(
            str(oid), {"state": "awaiting_media", "duration": 12.0}
        )

        assert updated.duration == 12.0
        update = collection.find_one_and_update.await_args.args[1]
        assert update["$set"]["state"] == "awaiting_media"
        assert "updated_at" in update["$set"]

    @pytest.mark.asyncio
    async def test_update_of_a_missing_recording(self, provider, collection):
        from bson import ObjectId

        collection.find_one_and_update = mock.AsyncMock(return_value=None)

        assert await provider.update_recording_session(str(ObjectId()), {}) is None

    @pytest.mark.asyncio
    async def test_append_event_pushes_onto_the_log(self, provider, collection):
        from bson import ObjectId

        oid = ObjectId()
        collection.find_one_and_update = mock.AsyncMock(return_value=self._doc(oid))
        event = {"version_id": "100"}

        await provider.append_recording_event(str(oid), event)

        update = collection.find_one_and_update.await_args.args[1]
        assert update["$push"] == {"events": event}
        assert "updated_at" in update["$set"]

    @pytest.mark.asyncio
    async def test_update_all_in_a_state(self, provider, collection):
        collection.update_many = mock.AsyncMock(
            return_value=mock.MagicMock(modified_count=3)
        )

        changed = await provider.update_recording_sessions_in_state(
            "segmenting", {"state": "failed"}
        )

        assert changed == 3
        query, update = collection.update_many.await_args.args
        assert query == {"state": "segmenting"}
        assert update["$set"]["state"] == "failed"
        assert "updated_at" in update["$set"]

    @pytest.mark.asyncio
    async def test_base_update_all_in_a_state_raises_not_implemented(self):
        with pytest.raises(NotImplementedError):
            await StorageProviderBase().update_recording_sessions_in_state("x", {})
