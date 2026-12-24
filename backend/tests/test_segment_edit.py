"""Tests for editing and reverting stored transcript segments."""

from datetime import datetime, timezone
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import pytest
from main import app, get_storage_provider_cached

from dna.events import EventType
from dna.models.session import Session
from dna.models.stored_segment import (
    SpeakerRename,
    StoredSegment,
    StoredSegmentCreate,
)
from dna.storage_providers.mongodb import MongoDBStorageProvider
from dna.transcription_providers.transcription_provider_base import (
    TranscriptionProviderBase,
)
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
            "original": {"text": "hello wurld", "speaker": "Speaker 1"},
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
        assert result.original.text == "hello wurld"
        assert result.original.speaker == "Speaker 1"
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
        assert result.original.text == "hello wurld"
        assert result.original.speaker == "Speaker 1"

    @pytest.mark.asyncio
    async def test_editing_back_to_the_original_reverts(self, provider):
        _use(provider, _edited_doc())

        result = await provider.edit_segment(
            "42", "7", "abc:speaker-0:1", "sam@example.com", text="hello wurld"
        )

        assert result.text == "hello wurld"
        assert result.edited_at is None
        assert result.original is None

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
        assert "original" not in segments.doc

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
        assert result.original.text == "hello wurld again"
        assert result.original.speaker == "Speaker 2"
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
            StoredSegment(
                **_edited_doc(
                    original={"text": "hello wurld again", "speaker": "Speaker 1"}
                )
            ),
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
        assert seg["original"]["text"] == "hello wurld again"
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
        assert body["original"] == {"text": "hello wurld", "speaker": "Speaker 1"}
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


RULE = SpeakerRename(original="Speaker 1", name="Cameron", created_by="sam@example.com")


def _rule_doc(**overrides) -> dict:
    """A segment whose speaker was renamed by a rule and nothing else."""
    return _doc(
        **{
            "speaker": "Cameron",
            "original": {"text": "hello wurld", "speaker": "Speaker 1"},
            "edited_at": NOW,
            "edited_by": "sam@example.com",
            "speaker_source": "rule",
            **overrides,
        }
    )


class TestSpeakerRenameUpdate:
    def _apply(self, doc, original="Speaker 1", name="Cameron"):
        return TranscriptionProviderBase.speaker_rename_update(
            doc, original, name, "sam@example.com", NOW
        )

    def test_untouched_segment_is_renamed_and_keeps_its_original(self):
        update = self._apply(_doc())

        assert update["$set"]["speaker"] == "Cameron"
        assert update["$set"]["original"] == {
            "text": "hello wurld",
            "speaker": "Speaker 1",
        }
        assert update["$set"]["speaker_source"] == "rule"
        assert update["$set"]["edited_by"] == "sam@example.com"

    def test_other_speakers_are_skipped(self):
        assert self._apply(_doc(speaker="Speaker 2")) is None

    def test_matches_original_not_displayed_name(self):
        # Displayed as "Speaker 1" by hand, but the transcriber said "Alex".
        doc = _edited_doc(
            speaker="Speaker 1", original={"text": "hello wurld", "speaker": "Alex"}
        )

        assert self._apply(doc) is None

    def test_text_only_edit_is_renamed(self):
        update = self._apply(_edited_doc())

        assert update["$set"]["speaker"] == "Cameron"
        assert "original" not in update["$set"]

    def test_hand_corrected_speaker_is_left_alone(self):
        assert self._apply(_edited_doc(speaker="Alex")) is None

    def test_reverted_segment_is_exempt(self):
        assert self._apply(_doc(speaker_source="exempt")) is None

    def test_changing_a_rule_updates_rule_renamed_segments(self):
        update = self._apply(_rule_doc(), name="Cam T")

        assert update["$set"]["speaker"] == "Cam T"

    def test_reapplying_the_same_rule_is_a_no_op(self):
        assert self._apply(_rule_doc()) is None

    def test_removing_a_rule_restores_an_otherwise_untouched_segment(self):
        update = self._apply(_rule_doc(), name="Speaker 1")

        assert update["$set"]["speaker"] == "Speaker 1"
        assert set(update["$unset"]) == {
            "original",
            "edited_at",
            "edited_by",
            "speaker_source",
        }

    def test_removing_a_rule_keeps_a_text_edit(self):
        update = self._apply(_rule_doc(text="hello world"), name="Speaker 1")

        assert update["$set"]["speaker"] == "Speaker 1"
        assert update["$unset"] == {"speaker_source": ""}

    def test_removing_a_rule_ignores_segments_it_never_renamed(self):
        assert self._apply(_doc(), name="Speaker 1") is None
        assert self._apply(_edited_doc(speaker="Alex"), name="Speaker 1") is None


class _Cursor:
    def __init__(self, docs):
        self._docs = docs

    def __aiter__(self):
        async def gen():
            for doc in self._docs:
                yield doc

        return gen()


class TestMongoSpeakerRules:
    @pytest.mark.asyncio
    async def test_rename_speaker_bulk_updates_matching_segments(self, provider):
        collection = MagicMock()
        collection.find.return_value = _Cursor(
            [_doc(_id="a"), _doc(_id="b"), _edited_doc(_id="c", speaker="Alex")]
        )
        collection.bulk_write = AsyncMock()
        client = MagicMock()
        client.dna.segments = collection
        provider._client = client

        updated = await provider.rename_speaker(
            ["42", "43"], "Speaker 1", "Cameron", "sam@example.com"
        )

        assert updated == 2
        assert collection.find.call_args.args[0]["playlist_id"] == {"$in": ["42", "43"]}
        assert len(collection.bulk_write.call_args.args[0]) == 2

    @pytest.mark.asyncio
    async def test_rename_speaker_with_no_matches_writes_nothing(self, provider):
        collection = MagicMock()
        collection.find.return_value = _Cursor([])
        collection.bulk_write = AsyncMock()
        client = MagicMock()
        client.dna.segments = collection
        provider._client = client

        assert await provider.rename_speaker(["42"], "Speaker 1", "Cameron", "x") == 0
        collection.bulk_write.assert_not_called()

    def _incoming(self, **overrides) -> StoredSegmentCreate:
        data = {
            "segment_id": "abc:speaker-0:1",
            "text": "hello wurld",
            "speaker": "Speaker 1",
            "absolute_start_time": "2026-11-29T12:00:00Z",
            "absolute_end_time": "2026-11-29T12:00:01Z",
        }
        data.update(overrides)
        return StoredSegmentCreate(**data)

    @pytest.mark.asyncio
    async def test_new_segment_is_stored_under_the_rule_name(self, provider):
        _use(provider, None)

        result, is_new = await provider.upsert_segment(
            "42", "7", "abc:speaker-0:1", self._incoming(), speaker_renames=[RULE]
        )

        assert is_new is True
        assert result.speaker == "Cameron"
        assert result.original.speaker == "Speaker 1"
        assert result.original.text == "hello wurld"
        assert result.speaker_source == "rule"
        assert result.edited_by == "sam@example.com"

    @pytest.mark.asyncio
    async def test_rule_does_not_touch_other_speakers(self, provider):
        _use(provider, None)

        result, _ = await provider.upsert_segment(
            "42",
            "7",
            "abc:speaker-0:1",
            self._incoming(speaker="Speaker 2"),
            speaker_renames=[RULE],
        )

        assert result.speaker == "Speaker 2"
        assert result.edited_at is None

    @pytest.mark.asyncio
    async def test_refinement_of_a_rule_renamed_segment_keeps_the_name(self, provider):
        _use(provider, _rule_doc())

        result, _ = await provider.upsert_segment(
            "42",
            "7",
            "abc:speaker-0:1",
            self._incoming(text="hello wurld again"),
            speaker_renames=[RULE],
        )

        assert result.speaker == "Cameron"
        assert result.original.text == "hello wurld again"

    @pytest.mark.asyncio
    async def test_reverted_segment_is_not_renamed_again(self, provider):
        segments = _use(provider, _rule_doc())

        reverted = await provider.revert_segment("42", "7", "abc:speaker-0:1")
        assert reverted.speaker == "Speaker 1"
        assert segments.doc["speaker_source"] == "exempt"

        result, _ = await provider.upsert_segment(
            "42", "7", "abc:speaker-0:1", self._incoming(), speaker_renames=[RULE]
        )

        assert result.speaker == "Speaker 1"
        assert result.edited_at is None

    @pytest.mark.asyncio
    async def test_hand_set_speaker_stops_following_the_rule(self, provider):
        segments = _use(provider, _rule_doc())

        result = await provider.edit_segment(
            "42", "7", "abc:speaker-0:1", "sam@example.com", speaker="Alex"
        )

        assert result.speaker == "Alex"
        assert "speaker_source" not in segments.doc


class TestServiceAppliesSpeakerRules:
    @pytest.mark.asyncio
    async def test_live_frame_and_pending_use_the_rule_name(self):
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
            speaker_renames=[RULE],
        )
        storage.upsert_segment.return_value = (StoredSegment(**_rule_doc()), True)
        publisher = AsyncMock()
        service = TranscriptionService(
            transcription_provider=AsyncMock(),
            storage_provider=storage,
            event_publisher=publisher,
        )
        times = {
            "absolute_start_time": "2026-11-29T12:00:00Z",
            "absolute_end_time": "2026-11-29T12:00:01Z",
        }

        await service.on_transcription_updated(
            {
                "platform": "google_meet",
                "meeting_id": "abc-def",
                "speaker": "Speaker 1",
                "confirmed": [
                    {"segment_id": "abc:speaker-0:1", "text": "hello wurld", **times}
                ],
                "pending": [
                    {
                        "segment_id": "p1",
                        "text": "and",
                        "speaker": "Speaker 1",
                        **times,
                    },
                    {"segment_id": "p2", "text": "hm", "speaker": "Speaker 2", **times},
                ],
            }
        )

        kwargs = storage.upsert_segment.call_args.kwargs
        assert kwargs["data"].speaker == "Speaker 1"
        assert kwargs["speaker_renames"] == [RULE]
        frame = publisher.ws_manager.broadcast.call_args.args[0]
        assert frame["speaker"] == "Cameron"
        assert frame["confirmed"][0]["speaker"] == "Cameron"
        assert [p["speaker"] for p in frame["pending"]] == ["Cameron", "Speaker 2"]


class TestRenameSpeakerEndpoint:
    URL = "/transcription/speaker-renames/42"

    def _session(self, **overrides) -> Session:
        data = {
            "_id": "507f1f77bcf86cd799439011",
            "project_id": "124",
            "name": "Morning",
            "playlist_ids": ["42", "43"],
        }
        data.update(overrides)
        return Session(**data)

    def test_renames_across_the_session_and_saves_the_rule(
        self, auth_client, storage, publish
    ):
        storage.get_sessions_containing_playlist.return_value = [self._session()]
        storage.rename_speaker.return_value = 5

        response = auth_client.post(
            self.URL, json={"original": " Speaker 1 ", "name": "Cameron"}
        )

        assert response.status_code == 200
        assert response.json() == {
            "updated": 5,
            "playlist_ids": ["42", "43"],
            "sessions": 1,
        }
        session_id, fields = storage.update_session.call_args.args
        assert session_id == "507f1f77bcf86cd799439011"
        assert fields["speaker_renames"] == [
            {
                "original": "Speaker 1",
                "name": "Cameron",
                "created_by": "test@example.com",
            }
        ]
        assert storage.rename_speaker.call_args.kwargs == {
            "playlist_ids": ["42", "43"],
            "original": "Speaker 1",
            "name": "Cameron",
            "edited_by": "test@example.com",
        }
        event_type, payload = publish.call_args.args
        assert event_type == EventType.SPEAKERS_RENAMED
        assert payload["playlist_ids"] == ["42", "43"]

    def test_new_rule_replaces_the_old_one_for_that_speaker(
        self, auth_client, storage, publish
    ):
        other = SpeakerRename(original="Speaker 2", name="Alex")
        storage.get_sessions_containing_playlist.return_value = [
            self._session(speaker_renames=[RULE, other])
        ]
        storage.rename_speaker.return_value = 0

        auth_client.post(self.URL, json={"original": "Speaker 1", "name": "Cam T"})

        rules = storage.update_session.call_args.args[1]["speaker_renames"]
        assert [(r["original"], r["name"]) for r in rules] == [
            ("Speaker 2", "Alex"),
            ("Speaker 1", "Cam T"),
        ]

    def test_speakers_merged_into_the_renamed_one_follow_it(
        self, auth_client, storage, publish
    ):
        merged = [
            SpeakerRename(original="Speaker 4", name="Speaker 1"),
            SpeakerRename(original="Speaker 3", name="Speaker 1"),
            SpeakerRename(original="Speaker 2", name="Sonya"),
        ]
        storage.get_sessions_containing_playlist.return_value = [
            self._session(speaker_renames=merged)
        ]
        storage.rename_speaker.return_value = 2

        response = auth_client.post(
            self.URL, json={"original": "Speaker 1", "name": "Cameron"}
        )

        rules = storage.update_session.call_args.args[1]["speaker_renames"]
        assert [(r["original"], r["name"]) for r in rules] == [
            ("Speaker 4", "Cameron"),
            ("Speaker 3", "Cameron"),
            ("Speaker 2", "Sonya"),
            ("Speaker 1", "Cameron"),
        ]
        renamed = [c.kwargs["original"] for c in storage.rename_speaker.call_args_list]
        assert renamed == ["Speaker 1", "Speaker 3", "Speaker 4"]
        assert all(
            c.kwargs["name"] == "Cameron" for c in storage.rename_speaker.call_args_list
        )
        assert response.json()["updated"] == 6
        assert [c.args[1]["original"] for c in publish.call_args_list] == renamed

    def test_removing_a_rule_leaves_merged_speakers_alone(
        self, auth_client, storage, publish
    ):
        merged = SpeakerRename(original="Speaker 4", name="Speaker 1")
        storage.get_sessions_containing_playlist.return_value = [
            self._session(speaker_renames=[RULE, merged])
        ]
        storage.rename_speaker.return_value = 1

        auth_client.post(self.URL, json={"original": "Speaker 1", "name": "Speaker 1"})

        rules = storage.update_session.call_args.args[1]["speaker_renames"]
        assert [(r["original"], r["name"]) for r in rules] == [
            ("Speaker 4", "Speaker 1")
        ]
        assert storage.rename_speaker.call_count == 1

    def test_same_name_as_original_removes_the_rule(
        self, auth_client, storage, publish
    ):
        storage.get_sessions_containing_playlist.return_value = [
            self._session(speaker_renames=[RULE])
        ]
        storage.rename_speaker.return_value = 3

        response = auth_client.post(
            self.URL, json={"original": "Speaker 1", "name": "Speaker 1"}
        )

        assert response.status_code == 200
        assert storage.update_session.call_args.args[1]["speaker_renames"] == []

    def test_playlist_without_a_session_still_renames_stored_segments(
        self, auth_client, storage, publish
    ):
        storage.get_sessions_containing_playlist.return_value = []
        storage.rename_speaker.return_value = 2

        response = auth_client.post(
            self.URL, json={"original": "Speaker 1", "name": "Cameron"}
        )

        assert response.json() == {"updated": 2, "playlist_ids": ["42"], "sessions": 0}
        storage.update_session.assert_not_called()

    @pytest.mark.parametrize(
        "body", [{"original": " ", "name": "x"}, {"original": "x", "name": ""}]
    )
    def test_rejects_blank_values(self, auth_client, storage, publish, body):
        response = auth_client.post(self.URL, json=body)

        assert response.status_code == 400
        storage.rename_speaker.assert_not_called()
