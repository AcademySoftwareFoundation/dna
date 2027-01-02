"""Tests for recording sessions: lifecycle, the in-review event log, the API."""

from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from main import app, get_prodtrack_provider_cached, get_storage_provider_cached

from dna.events import EventType, get_event_publisher, reset_event_publisher
from dna.models.recording_session import (
    CreateRecordingSessionRequest,
    RecordingSession,
    RecordingState,
)
from dna.models.session import Session
from dna.recording import av_recording_enabled
from dna.recording.service import (
    RecordingConflictError,
    can_transition,
    log_in_review_change,
    start_recording,
    stop_recording,
)
from dna.storage_providers.storage_provider_base import StorageProviderBase

client = TestClient(app)

SESSION_ID = "507f1f77bcf86cd799439011"
USER = "ada@example.com"


def make_session(**overrides) -> Session:
    data = {
        "_id": SESSION_ID,
        "project_id": "124",
        "name": "Morning dailies",
        "playlist_ids": ["45"],
        "in_review_playlist_id": None,
        "in_review_version_id": None,
        "in_review_pinned": False,
    }
    data.update(overrides)
    return Session(**data)


class FakeStorage(StorageProviderBase):
    """Recording sessions and DNA sessions held in memory."""

    def __init__(self, session: Optional[Session] = None) -> None:
        self.session = session or make_session()
        self.recordings: dict[str, dict] = {}

    async def get_session(self, session_id: str) -> Optional[Session]:
        return self.session if session_id == self.session.id else None

    async def update_session(self, session_id, update_fields, unset_fields=None):
        self.session = self.session.model_copy(update=update_fields)
        return self.session

    async def create_recording_session(self, data: dict) -> RecordingSession:
        recording_id = f"rec{len(self.recordings) + 1}"
        self.recordings[recording_id] = {**data, "_id": recording_id}
        return RecordingSession(**self.recordings[recording_id])

    async def get_recording_session(self, recording_id: str):
        doc = self.recordings.get(recording_id)
        return RecordingSession(**doc) if doc else None

    async def get_recording_sessions_for_session(self, session_id, states=None):
        return [
            RecordingSession(**doc)
            for doc in self.recordings.values()
            if doc["session_id"] == session_id
            and (states is None or doc["state"] in states)
        ]

    async def update_recording_session(self, recording_id, update_fields):
        doc = self.recordings.get(recording_id)
        if doc is None:
            return None
        doc.update(update_fields)
        return RecordingSession(**doc)

    async def append_recording_event(self, recording_id, event):
        doc = self.recordings.get(recording_id)
        if doc is None:
            return None
        doc["events"].append(event)
        return RecordingSession(**doc)


def create_request(**fields) -> CreateRecordingSessionRequest:
    return CreateRecordingSessionRequest(**{"source": "fake", **fields})


@pytest.fixture(autouse=True)
def _reset():
    yield
    reset_event_publisher()
    app.dependency_overrides.clear()


@pytest.fixture
def published():
    """Events broadcast during the test, as (type, payload) pairs."""
    seen: list[tuple[EventType, dict]] = []

    async def record(event_type, payload):
        seen.append((event_type, payload))

    get_event_publisher().subscribe_all(record)
    return seen


class TestFeatureFlag:
    def test_off_by_default(self, monkeypatch):
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING", raising=False)
        assert av_recording_enabled() is False

    def test_on_when_set(self, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "True")
        assert av_recording_enabled() is True


class TestStateMachine:
    def test_forward_path(self):
        assert can_transition(RecordingState.RECORDING, RecordingState.AWAITING_MEDIA)
        assert can_transition(RecordingState.AWAITING_MEDIA, RecordingState.SEGMENTING)
        assert can_transition(RecordingState.SEGMENTING, RecordingState.READY)

    def test_cannot_skip_or_go_back(self):
        assert not can_transition(RecordingState.RECORDING, RecordingState.READY)
        assert not can_transition(RecordingState.READY, RecordingState.RECORDING)
        assert not can_transition(
            RecordingState.AWAITING_MEDIA, RecordingState.RECORDING
        )

    def test_any_working_state_can_fail_and_a_failed_cut_can_retry(self):
        for state in (
            RecordingState.RECORDING,
            RecordingState.AWAITING_MEDIA,
            RecordingState.SEGMENTING,
        ):
            assert can_transition(state, RecordingState.FAILED)
        assert can_transition(RecordingState.FAILED, RecordingState.SEGMENTING)


class TestLifecycle:
    async def test_start_creates_a_recording_on_the_server_clock(self, published):
        storage = FakeStorage()

        recording = await start_recording(
            storage, storage.session, create_request(), USER
        )

        assert recording.state == RecordingState.RECORDING
        assert recording.session_id == SESSION_ID
        assert recording.source == "fake"
        assert recording.started_by == USER
        assert list(recording.clocks) == ["server"]
        assert recording.events == []
        assert published == [
            (
                EventType.RECORDING_STATUS_CHANGED,
                {
                    "recording_id": recording.id,
                    "session_id": SESSION_ID,
                    "state": "recording",
                    "error": None,
                },
            )
        ]

    async def test_start_logs_the_version_already_in_review(self):
        storage = FakeStorage(
            make_session(in_review_playlist_id="45", in_review_version_id="6990")
        )

        recording = await start_recording(
            storage, storage.session, create_request(), USER
        )

        assert len(recording.events) == 1
        first = recording.events[0]
        assert (first.playlist_id, first.version_id) == ("45", "6990")
        assert first.session_time == 0.0

    async def test_start_with_a_client_clock_times_tracks_on_it(self):
        storage = FakeStorage()
        request = create_request(
            client_started_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
            tracks=[{"id": "screen", "kind": "video", "role": "screen"}],
        )

        recording = await start_recording(storage, storage.session, request, USER)

        assert set(recording.clocks) == {"server", "client"}
        assert recording.tracks[0].clock == "client"

    async def test_tracks_without_a_client_clock_use_the_server_clock(self):
        storage = FakeStorage()
        request = create_request(tracks=[{"id": "mic", "kind": "audio"}])

        recording = await start_recording(storage, storage.session, request, USER)

        assert recording.tracks[0].clock == "server"

    async def test_a_session_cannot_be_recorded_twice_at_once(self):
        storage = FakeStorage()
        await start_recording(storage, storage.session, create_request(), USER)

        with pytest.raises(RecordingConflictError):
            await start_recording(storage, storage.session, create_request(), USER)

    async def test_a_session_can_be_recorded_again_after_a_stop(self):
        storage = FakeStorage()
        first = await start_recording(storage, storage.session, create_request(), USER)
        await stop_recording(storage, first)

        second = await start_recording(storage, storage.session, create_request(), USER)

        assert second.id != first.id

    async def test_stop_waits_for_media_and_records_the_duration(self, published):
        storage = FakeStorage()
        started = datetime(2020, 1, 1, tzinfo=timezone.utc)
        recording = await start_recording(
            storage, storage.session, create_request(client_started_at=started), USER
        )

        stopped = await stop_recording(
            storage, recording, started + timedelta(seconds=95.5)
        )

        assert stopped.state == RecordingState.AWAITING_MEDIA
        assert stopped.duration == pytest.approx(95.5)
        assert published[-1][1]["state"] == "awaiting_media"

    async def test_stop_without_a_client_time_uses_arrival(self):
        storage = FakeStorage()
        recording = await start_recording(
            storage, storage.session, create_request(), USER
        )

        stopped = await stop_recording(storage, recording)

        assert 0.0 <= stopped.duration < 5.0

    async def test_stop_twice_is_a_conflict(self):
        storage = FakeStorage()
        recording = await start_recording(
            storage, storage.session, create_request(), USER
        )
        stopped = await stop_recording(storage, recording)

        with pytest.raises(RecordingConflictError):
            await stop_recording(storage, stopped)

    async def test_stop_of_a_recording_that_vanished(self):
        storage = FakeStorage()
        recording = await start_recording(
            storage, storage.session, create_request(), USER
        )
        storage.recordings.clear()

        with pytest.raises(LookupError):
            await stop_recording(storage, recording)


class TestInReviewLog:
    async def _recording(self, storage, **request_fields):
        return await start_recording(
            storage, storage.session, create_request(**request_fields), USER
        )

    async def _move(self, storage, version_id, occurred_at=None, playlist_id="45"):
        storage.session = storage.session.model_copy(
            update={
                "in_review_playlist_id": playlist_id if version_id else None,
                "in_review_version_id": version_id,
            }
        )
        await log_in_review_change(storage, storage.session, occurred_at)

    async def test_changes_are_logged_in_order_on_the_client_clock(self):
        storage = FakeStorage()
        started = datetime(2020, 1, 1, tzinfo=timezone.utc)
        recording = await self._recording(storage, client_started_at=started)

        await self._move(storage, "100", started + timedelta(seconds=10))
        await self._move(storage, "200", started + timedelta(seconds=70.25))

        events = (await storage.get_recording_session(recording.id)).events
        assert [(e.version_id, e.session_time, e.clock) for e in events] == [
            ("100", pytest.approx(10.0), "client"),
            ("200", pytest.approx(70.25), "client"),
        ]

    async def test_client_clock_far_from_the_server_clock_does_not_matter(self):
        """Sender and DNA disagree about the time of day by decades."""
        storage = FakeStorage()
        started = datetime(1999, 12, 31, 23, 59, 50, tzinfo=timezone.utc)
        recording = await self._recording(storage, client_started_at=started)

        await self._move(storage, "100", started + timedelta(seconds=30))

        event = (await storage.get_recording_session(recording.id)).events[0]
        assert event.session_time == pytest.approx(30.0)

    async def test_without_a_client_time_the_arrival_time_is_used(self):
        storage = FakeStorage()
        started = datetime(2020, 1, 1, tzinfo=timezone.utc)
        recording = await self._recording(storage, client_started_at=started)

        await self._move(storage, "100")

        event = (await storage.get_recording_session(recording.id)).events[0]
        assert event.clock == "server"
        assert 0.0 <= event.session_time < 5.0

    async def test_a_client_time_is_ignored_without_a_client_clock(self):
        storage = FakeStorage()
        recording = await self._recording(storage)

        await self._move(storage, "100", datetime(2020, 1, 1, tzinfo=timezone.utc))

        event = (await storage.get_recording_session(recording.id)).events[0]
        assert event.clock == "server"
        assert 0.0 <= event.session_time < 5.0

    async def test_a_change_from_before_the_start_belongs_to_the_start(self):
        storage = FakeStorage()
        started = datetime(2020, 1, 1, tzinfo=timezone.utc)
        recording = await self._recording(storage, client_started_at=started)

        await self._move(storage, "100", started - timedelta(seconds=3))

        event = (await storage.get_recording_session(recording.id)).events[0]
        assert event.session_time == 0.0

    async def test_the_same_version_again_is_not_logged_twice(self):
        """A pin change or a repeated request leaves the version unchanged."""
        storage = FakeStorage()
        recording = await self._recording(storage)

        await self._move(storage, "100")
        await self._move(storage, "100")

        assert len((await storage.get_recording_session(recording.id)).events) == 1

    async def test_returning_to_a_version_is_logged_again(self):
        storage = FakeStorage()
        recording = await self._recording(storage)

        for version_id in ("100", "200", "100"):
            await self._move(storage, version_id)

        events = (await storage.get_recording_session(recording.id)).events
        assert [e.version_id for e in events] == ["100", "200", "100"]

    async def test_clearing_in_review_is_logged(self):
        storage = FakeStorage()
        recording = await self._recording(storage)

        await self._move(storage, "100")
        await self._move(storage, None)

        events = (await storage.get_recording_session(recording.id)).events
        assert [(e.playlist_id, e.version_id) for e in events] == [
            ("45", "100"),
            (None, None),
        ]

    async def test_nothing_in_review_at_the_start_and_still_nothing(self):
        storage = FakeStorage()
        recording = await self._recording(storage)

        await self._move(storage, None)

        assert (await storage.get_recording_session(recording.id)).events == []

    async def test_a_stopped_recording_logs_nothing_more(self):
        storage = FakeStorage()
        recording = await self._recording(storage)
        await stop_recording(storage, recording)

        await self._move(storage, "100")

        assert (await storage.get_recording_session(recording.id)).events == []

    async def test_a_storage_failure_is_swallowed(self):
        storage = mock.AsyncMock()
        storage.get_recording_sessions_for_session.side_effect = RuntimeError("down")

        await log_in_review_change(storage, make_session())


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "true")
    storage = FakeStorage()
    app.dependency_overrides[get_storage_provider_cached] = lambda: storage
    app.dependency_overrides[get_prodtrack_provider_cached] = lambda: mock.MagicMock()
    return storage


class TestRecordingApi:
    def test_routes_are_404_when_recording_is_off(self, monkeypatch):
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING", raising=False)
        storage = FakeStorage()
        app.dependency_overrides[get_storage_provider_cached] = lambda: storage
        app.dependency_overrides[get_prodtrack_provider_cached] = (
            lambda: mock.MagicMock()
        )

        responses = [
            client.post(f"/sessions/{SESSION_ID}/recordings", json={"source": "rv"}),
            client.get(f"/sessions/{SESSION_ID}/recordings"),
            client.get("/recordings/rec1"),
            client.post("/recordings/rec1/stop"),
        ]

        assert [r.status_code for r in responses] == [404, 404, 404, 404]
        assert storage.recordings == {}

    def test_start_get_list_stop(self, enabled):
        created = client.post(
            f"/sessions/{SESSION_ID}/recordings",
            json={
                "source": "rv",
                "tracks": [{"id": "screen", "kind": "video", "role": "screen"}],
            },
            headers={"Authorization": f"Bearer {USER}"},
        )
        assert created.status_code == 201
        body = created.json()
        assert body["state"] == "recording"
        assert body["started_by"] == USER
        recording_id = body["_id"]

        fetched = client.get(f"/recordings/{recording_id}")
        assert fetched.status_code == 200
        assert fetched.json()["tracks"][0]["id"] == "screen"

        listed = client.get(f"/sessions/{SESSION_ID}/recordings")
        assert [r["_id"] for r in listed.json()] == [recording_id]

        stopped = client.post(f"/recordings/{recording_id}/stop")
        assert stopped.status_code == 200
        assert stopped.json()["state"] == "awaiting_media"

    def test_stop_accepts_the_senders_stop_time(self, enabled):
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings",
            json={"source": "rv", "client_started_at": "2020-01-01T00:00:00Z"},
        ).json()["_id"]

        stopped = client.post(
            f"/recordings/{recording_id}/stop",
            json={"occurred_at": "2020-01-01T00:02:00Z"},
        )

        assert stopped.json()["duration"] == pytest.approx(120.0)

    def test_start_on_an_unknown_session_is_404(self, enabled):
        response = client.post("/sessions/nope/recordings", json={"source": "rv"})
        assert response.status_code == 404

    def test_list_on_an_unknown_session_is_404(self, enabled):
        assert client.get("/sessions/nope/recordings").status_code == 404

    def test_unknown_recording_is_404(self, enabled):
        assert client.get("/recordings/nope").status_code == 404
        assert client.post("/recordings/nope/stop").status_code == 404

    def test_second_start_is_409(self, enabled):
        url = f"/sessions/{SESSION_ID}/recordings"
        assert client.post(url, json={"source": "rv"}).status_code == 201
        assert client.post(url, json={"source": "rv"}).status_code == 409

    def test_second_stop_is_409(self, enabled):
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings", json={"source": "rv"}
        ).json()["_id"]
        assert client.post(f"/recordings/{recording_id}/stop").status_code == 200
        assert client.post(f"/recordings/{recording_id}/stop").status_code == 409

    def test_stop_of_a_recording_removed_meanwhile_is_404(self, enabled):
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings", json={"source": "rv"}
        ).json()["_id"]
        enabled.update_recording_session = mock.AsyncMock(return_value=None)

        assert client.post(f"/recordings/{recording_id}/stop").status_code == 404

    def test_duplicate_track_ids_are_rejected(self, enabled):
        response = client.post(
            f"/sessions/{SESSION_ID}/recordings",
            json={
                "source": "rv",
                "tracks": [
                    {"id": "a", "kind": "video"},
                    {"id": "a", "kind": "audio"},
                ],
            },
        )
        assert response.status_code == 422


class TestInReviewRouteLogsToRecordings:
    def test_in_review_changes_reach_the_recording(self, enabled):
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings",
            json={"source": "rv", "client_started_at": "2020-01-01T00:00:00Z"},
        ).json()["_id"]

        for version_id, occurred_at in (
            ("100", "2020-01-01T00:00:05Z"),
            ("200", "2020-01-01T00:01:00Z"),
        ):
            response = client.put(
                f"/sessions/{SESSION_ID}/in-review",
                json={
                    "in_review_playlist_id": "45",
                    "in_review_version_id": version_id,
                    "occurred_at": occurred_at,
                },
            )
            assert response.status_code == 200

        events = client.get(f"/recordings/{recording_id}").json()["events"]
        assert [(e["version_id"], e["session_time"]) for e in events] == [
            ("100", pytest.approx(5.0)),
            ("200", pytest.approx(60.0)),
        ]

    def test_a_rejected_change_to_a_pinned_version_is_not_logged(self, enabled):
        enabled.session = make_session(
            in_review_playlist_id="45",
            in_review_version_id="100",
            in_review_pinned=True,
        )
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings", json={"source": "rv"}
        ).json()["_id"]

        response = client.put(
            f"/sessions/{SESSION_ID}/in-review",
            json={"in_review_playlist_id": "45", "in_review_version_id": "200"},
        )

        assert response.status_code == 409
        events = client.get(f"/recordings/{recording_id}").json()["events"]
        assert [e["version_id"] for e in events] == ["100"]

    def test_recordings_are_not_touched_when_recording_is_off(self, monkeypatch):
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING", raising=False)
        storage = mock.AsyncMock()
        storage.get_session.return_value = make_session()
        storage.update_session.return_value = make_session(
            in_review_playlist_id="45", in_review_version_id="100"
        )
        app.dependency_overrides[get_storage_provider_cached] = lambda: storage

        response = client.put(
            f"/sessions/{SESSION_ID}/in-review",
            json={"in_review_playlist_id": "45", "in_review_version_id": "100"},
        )

        assert response.status_code == 200
        storage.get_recording_sessions_for_session.assert_not_awaited()
        storage.append_recording_event.assert_not_awaited()
