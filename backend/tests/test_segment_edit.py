"""Tests for editing and reverting stored transcript segments."""

from datetime import datetime, timezone
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import pytest
from main import app, get_storage_provider_cached

from dna.events import EventType
from dna.models.session import Session
from dna.models.stored_segment import StoredSegment, StoredSegmentCreate
from dna.storage_providers.mongodb import MongoDBStorageProvider
from dna.transcription_service import TranscriptionService

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
URL = "/transcription/segments/42/7/abc:speaker-0:1"


def _doc(**overrides) -> dict:
    doc = {
        "_id": "abc123",
        "segment_id": "abc:speaker-0:1",
        "playlist_id": "42",
        "version_id": "7",
        "text": "hello wurld",
        "speaker": "Speaker 1",
        "absolute_start_time": "2026-11-29T12:00:00Z",
        "absolute_end_time": "2026-11-29T12:00:01Z",
        "created_at": NOW,
        "updated_at": NOW,
    }
    doc.update(overrides)
    return doc


def _edited_doc(**overrides) -> dict:
    return _doc(
        **{
            "text": "hello world",
            "original_text": "hello wurld",
            "original_speaker": "Speaker 1",
            "edited_at": NOW,
            "edited_by": "sam@example.com",
            **overrides,
        }
    )


class _FakeSegments:
    """Minimal in-memory stand-in for the Mongo `segments` collection."""

    def __init__(self, doc: dict | None):
        self.doc = doc

    async def find_one(self, query):
        return dict(self.doc) if self.doc is not None else None

    async def find_one_and_update(self, query, update, **kwargs):
        if self.doc is None:
            if not kwargs.get("upsert"):
                return None
            self.doc = {"_id": "new", **update.get("$setOnInsert", {})}
        self.doc.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            self.doc.pop(key, None)
        return dict(self.doc)


@pytest.fixture
def provider():
    with mock.patch.dict("os.environ", {"MONGODB_URL": "mongodb://localhost:27017"}):
        yield MongoDBStorageProvider()


def _use(provider: MongoDBStorageProvider, doc: dict | None) -> _FakeSegments:
    segments = _FakeSegments(doc)
    client = MagicMock()
    client.dna.segments = segments
    provider._client = client
    return segments


class TestMongoEditSegment:
    @pytest.mark.asyncio
    async def test_first_edit_keeps_the_original(self, provider):
        _use(provider, _doc())

        result = await provider.edit_segment(
            "42", "7", "abc:speaker-0:1", "sam@example.com", text="hello world"
        )

        assert result.text == "hello world"
        assert result.speaker == "Speaker 1"
        assert result.original_text == "hello wurld"
        assert result.original_speaker == "Speaker 1"
        assert result.edited_by == "sam@example.com"
        assert result.edited_at is not None

    @pytest.mark.asyncio
    async def test_second_edit_does_not_replace_the_original(self, provider):
        _use(provider, _edited_doc())

        result = await provider.edit_segment(
            "42", "7", "abc:speaker-0:1", "sam@example.com", speaker="Alex"
        )

        assert result.text == "hello world"
        assert result.speaker == "Alex"
        assert result.original_text == "hello wurld"
        assert result.original_speaker == "Speaker 1"

    @pytest.mark.asyncio
    async def test_editing_back_to_the_original_reverts(self, provider):
        _use(provider, _edited_doc())

        result = await provider.edit_segment(
            "42", "7", "abc:speaker-0:1", "sam@example.com", text="hello wurld"
        )

        assert result.text == "hello wurld"
        assert result.edited_at is None
        assert result.original_text is None

    @pytest.mark.asyncio
    async def test_edit_missing_segment_returns_none(self, provider):
        _use(provider, None)

        result = await provider.edit_segment(
            "42", "7", "nope", "sam@example.com", text="x"
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_revert_restores_text_and_speaker(self, provider):
        segments = _use(provider, _edited_doc(speaker="Alex"))

        result = await provider.revert_segment("42", "7", "abc:speaker-0:1")

        assert result.text == "hello wurld"
        assert result.speaker == "Speaker 1"
        assert result.edited_at is None
        assert result.edited_by is None
        assert "original_text" not in segments.doc

    @pytest.mark.asyncio
    async def test_revert_unedited_segment_is_a_no_op(self, provider):
        _use(provider, _doc())

        result = await provider.revert_segment("42", "7", "abc:speaker-0:1")

        assert result.text == "hello wurld"
        assert result.edited_at is None

    @pytest.mark.asyncio
    async def test_revert_missing_segment_returns_none(self, provider):
        _use(provider, None)

        assert await provider.revert_segment("42", "7", "nope") is None

    @pytest.mark.asyncio
    async def test_transcriber_refinement_does_not_overwrite_an_edit(self, provider):
        _use(provider, _edited_doc())
        data = StoredSegmentCreate(
            segment_id="abc:speaker-0:1",
            text="hello wurld again",
            speaker="Speaker 2",
            absolute_start_time="2026-11-29T12:00:00Z",
            absolute_end_time="2026-11-29T12:00:02Z",
        )

        result, is_new = await provider.upsert_segment(
            "42", "7", "abc:speaker-0:1", data
        )

        assert is_new is False
        assert result.text == "hello world"
        assert result.speaker == "Speaker 1"
        assert result.original_text == "hello wurld again"
        assert result.original_speaker == "Speaker 2"
        assert result.absolute_end_time == "2026-11-29T12:00:02Z"


class TestBroadcastOfEditedSegment:
    @pytest.mark.asyncio
    async def test_tick_for_edited_segment_broadcasts_the_edit(self):
        storage = AsyncMock()
        storage.get_session_by_meeting_id.return_value = Session(
            _id="507f1f77bcf86cd799439011",
            project_id="124",
            name="Morning",
            playlist_ids=["42"],
            in_review_playlist_id="42",
            in_review_version_id="7",
            meeting_id="abc-def",
            platform="google_meet",
        )
        storage.upsert_segment.return_value = (
            StoredSegment(**_edited_doc(original_text="hello wurld again")),
            False,
        )
        publisher = AsyncMock()
        service = TranscriptionService(
            transcription_provider=AsyncMock(),
            storage_provider=storage,
            event_publisher=publisher,
        )

        await service.on_transcription_updated(
            {
                "platform": "google_meet",
                "meeting_id": "abc-def",
                "speaker": "Speaker 1",
                "confirmed": [
                    {
                        "segment_id": "abc:speaker-0:1",
                        "text": "hello wurld again",
                        "speaker": "Speaker 1",
                        "absolute_start_time": "2026-11-29T12:00:00Z",
                        "absolute_end_time": "2026-11-29T12:00:02Z",
                    }
                ],
                "pending": [],
            }
        )

        seg = publisher.ws_manager.broadcast.call_args.args[0]["confirmed"][0]
        assert seg["text"] == "hello world"
        assert seg["original_text"] == "hello wurld again"
        assert seg["edited_by"] == "sam@example.com"


@pytest.fixture
def storage():
    provider = AsyncMock()
    app.dependency_overrides[get_storage_provider_cached] = lambda: provider
    yield provider
    app.dependency_overrides.clear()


@pytest.fixture
def publish():
    with mock.patch("main.get_event_publisher") as get_publisher:
        get_publisher.return_value.publish = AsyncMock()
        yield get_publisher.return_value.publish


class TestEditSegmentEndpoint:
    def test_edit_stores_and_publishes(self, auth_client, storage, publish):
        storage.edit_segment.return_value = StoredSegment(**_edited_doc())

        response = auth_client.patch(URL, json={"text": "  hello world  "})

        assert response.status_code == 200
        body = response.json()
        assert body["text"] == "hello world"
        assert body["original_text"] == "hello wurld"
        kwargs = storage.edit_segment.call_args.kwargs
        assert kwargs["segment_id"] == "abc:speaker-0:1"
        assert kwargs["text"] == "hello world"
        assert kwargs["speaker"] is None
        assert kwargs["edited_by"] == "test@example.com"
        event_type, payload = publish.call_args.args
        assert event_type == EventType.SEGMENT_UPDATED
        assert payload["playlist_id"] == "42"
        assert payload["version_id"] == "7"
        assert payload["segment"]["text"] == "hello world"

    @pytest.mark.parametrize(
        "body", [{}, {"text": "   "}, {"speaker": ""}, {"text": "ok", "speaker": " "}]
    )
    def test_edit_rejects_empty_values(self, auth_client, storage, publish, body):
        response = auth_client.patch(URL, json=body)

        assert response.status_code == 400
        storage.edit_segment.assert_not_called()
        publish.assert_not_called()

    def test_edit_missing_segment_is_404(self, auth_client, storage, publish):
        storage.edit_segment.return_value = None

        response = auth_client.patch(URL, json={"speaker": "Alex"})

        assert response.status_code == 404
        publish.assert_not_called()

    def test_revert_restores_and_publishes(self, auth_client, storage, publish):
        storage.revert_segment.return_value = StoredSegment(**_doc())

        response = auth_client.post(f"{URL}/revert")

        assert response.status_code == 200
        assert response.json()["edited_at"] is None
        assert publish.call_args.args[0] == EventType.SEGMENT_UPDATED

    def test_revert_missing_segment_is_404(self, auth_client, storage, publish):
        storage.revert_segment.return_value = None

        response = auth_client.post(f"{URL}/revert")

        assert response.status_code == 404
