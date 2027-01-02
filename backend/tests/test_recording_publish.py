"""Tests for publishing recording clips, with a mocked tracking provider."""

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from main import app, get_prodtrack_provider_cached, get_storage_provider_cached

from dna.events import reset_event_publisher
from dna.models.recording_session import RecordingSession
from tests.test_recording_sessions import SESSION_ID, FakeStorage, make_session

client = TestClient(app)
USER = "ada@example.com"
AUTH = {"Authorization": f"Bearer {USER}"}


class PublishStorage(FakeStorage):
    """FakeStorage plus the playlist lookup and transcript bookkeeping."""

    def __init__(self, session=None) -> None:
        super().__init__(session)
        self.transcripts: dict[tuple, SimpleNamespace] = {}

    async def get_sessions_containing_playlist(self, playlist_id):
        return [self.session] if playlist_id in self.session.playlist_ids else []

    async def get_published_transcript(self, playlist_id, version_id, meeting_id):
        return self.transcripts.get((playlist_id, version_id, meeting_id))

    async def upsert_published_transcript(self, data):
        key = (data.playlist_id, data.version_id, data.meeting_id)
        self.transcripts[key] = SimpleNamespace(**data.model_dump())
        return self.transcripts[key]


def segment(folder: Path, version_id: str, clip_index: int, **overrides) -> dict:
    name = f"version-{version_id}_recording_2026-10-14_170000_clip{clip_index:02d}"
    path = folder / f"{name}.mp4"
    path.write_bytes(b"clip")
    data = {
        "playlist_id": "45",
        "version_id": version_id,
        "clip_index": clip_index,
        "start": 0.0,
        "end": 30.0,
        "name": name,
        "path": str(path),
    }
    data.update(overrides)
    return data


def add_recording(storage, recording_id: str, segments: list[dict], state="ready"):
    storage.recordings[recording_id] = {
        "_id": recording_id,
        "session_id": SESSION_ID,
        "source": "fake",
        "state": state,
        "t0": datetime(2026, 10, 14, 17, 0, 0, tzinfo=timezone.utc),
        "started_by": USER,
        "segments": segments,
    }


@pytest.fixture(autouse=True)
def _reset():
    yield
    reset_event_publisher()
    app.dependency_overrides.clear()


@pytest.fixture
def storage(monkeypatch) -> PublishStorage:
    monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "true")
    monkeypatch.setenv("SHOTGRID_TRANSCRIPT_ENTITY", "CustomEntity14")
    fake = PublishStorage()
    app.dependency_overrides[get_storage_provider_cached] = lambda: fake
    return fake


@pytest.fixture
def shotgrid():
    """A mocked tracking client that hands out row 312 and versions 9001, 9002…"""
    sg = mock.MagicMock()
    sg.publish_transcript.return_value = "312"
    sg.publish_recording_clip.side_effect = [str(9001 + i) for i in range(20)]
    app.dependency_overrides[get_prodtrack_provider_cached] = lambda: sg
    return sg


def publish(version_id="100"):
    return client.post(
        "/playlists/45/publish-recording", json={"version_id": version_id}, headers=AUTH
    )


class TestPublish:
    def test_each_clip_becomes_a_version_linked_only_from_the_row(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(
            storage, "rec1", [segment(tmp_path, "100", 1), segment(tmp_path, "100", 2)]
        )

        response = publish()

        assert response.status_code == 200
        assert response.json() == {
            "entity_id": "312",
            "outcome": "published",
            "published_count": 2,
            "skipped_count": 0,
            "clip_version_ids": ["9001", "9002"],
        }
        uploads = [c.kwargs for c in shotgrid.publish_recording_clip.call_args_list]
        assert [u["name"] for u in uploads] == [
            "version-100_recording_2026-10-14_170000_clip01",
            "version-100_recording_2026-10-14_170000_clip02",
        ]
        # A clip version gets a project, a name, a file and an author: no
        # shot and no reviewed version.
        assert set(uploads[0]) == {"project_id", "name", "path", "author_email"}
        assert uploads[0]["project_id"] == "124"
        assert uploads[0]["author_email"] == USER
        links = [c.kwargs for c in shotgrid.link_recording_clip.call_args_list]
        assert links == [
            {
                "entity_type": "CustomEntity14",
                "entity_id": "312",
                "clip_version_id": "9001",
            },
            {
                "entity_type": "CustomEntity14",
                "entity_id": "312",
                "clip_version_id": "9002",
            },
        ]

    def test_the_row_is_created_once_with_an_empty_body_and_the_reviewed_version(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(
            storage, "rec1", [segment(tmp_path, "100", 1), segment(tmp_path, "100", 2)]
        )

        publish()

        shotgrid.publish_transcript.assert_called_once()
        row = shotgrid.publish_transcript.call_args.kwargs
        assert row["version_id"] == "100"
        assert row["playlist_id"] == "45"
        assert row["project_id"] == "124"
        assert row["body"] == ""
        assert row["platform"] is None
        assert row["meeting_id"] == f"dna-session-{SESSION_ID}"
        assert row["meeting_date"].isoformat() == "2026-10-14"
        (bookkept,) = storage.transcripts.values()
        assert (bookkept.entity_type, bookkept.entity_id) == ("CustomEntity14", "312")
        assert bookkept.segments_count == 0

    def test_an_already_published_transcript_row_is_reused(
        self, storage, shotgrid, tmp_path
    ):
        storage.session = make_session(
            meeting_id="abc-defg-hij", platform="google_meet"
        )
        storage.transcripts[("45", "100", "abc-defg-hij")] = SimpleNamespace(
            entity_type="CustomEntity01", entity_id="77"
        )
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])

        response = publish()

        assert response.json()["entity_id"] == "77"
        shotgrid.publish_transcript.assert_not_called()
        link = shotgrid.link_recording_clip.call_args.kwargs
        # The slot the row was created in, not today's setting.
        assert (link["entity_type"], link["entity_id"]) == ("CustomEntity01", "77")

    def test_a_meeting_is_used_for_the_row_when_the_session_has_one(
        self, storage, shotgrid, tmp_path
    ):
        storage.session = make_session(
            meeting_id="abc-defg-hij", platform="google_meet"
        )
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])

        publish()

        row = shotgrid.publish_transcript.call_args.kwargs
        assert (row["meeting_id"], row["platform"]) == ("abc-defg-hij", "google_meet")

    def test_only_the_requested_versions_clips_on_this_playlist_are_sent(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(
            storage,
            "rec1",
            [
                segment(tmp_path, "100", 1),
                segment(tmp_path, "200", 1),
                segment(tmp_path, "100", 2, playlist_id="46"),
            ],
        )

        response = publish("100")

        assert response.json()["published_count"] == 1
        assert shotgrid.publish_recording_clip.call_count == 1

    def test_clips_from_several_recordings_share_the_row(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        later = tmp_path / "later"
        later.mkdir()
        add_recording(storage, "rec2", [segment(later, "100", 1)])

        response = publish()

        assert response.json()["published_count"] == 2
        shotgrid.publish_transcript.assert_called_once()

    def test_publishing_again_sends_nothing(self, storage, shotgrid, tmp_path):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        publish()

        again = publish()

        assert again.json() == {
            "entity_id": "312",
            "outcome": "skipped",
            "published_count": 0,
            "skipped_count": 1,
            "clip_version_ids": ["9001"],
        }
        assert shotgrid.publish_recording_clip.call_count == 1
        assert shotgrid.link_recording_clip.call_count == 1

    def test_only_new_clips_are_sent_after_another_recording(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        publish()
        later = tmp_path / "later"
        later.mkdir()
        add_recording(storage, "rec2", [segment(later, "100", 1)])

        response = publish()

        assert (
            response.json()["published_count"],
            response.json()["skipped_count"],
        ) == (
            1,
            1,
        )
        assert response.json()["clip_version_ids"] == ["9001", "9002"]

    def test_bookkeeping_is_stored_on_the_clip(self, storage, shotgrid, tmp_path):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])

        publish()

        stored = RecordingSession(**storage.recordings["rec1"]).segments[0]
        assert stored.published_version_id == "9001"
        assert stored.published_entity_id == "312"
        assert stored.published_at is not None

    def test_the_clip_file_stays_on_disk(self, storage, shotgrid, tmp_path):
        clip = segment(tmp_path, "100", 1)
        add_recording(storage, "rec1", [clip])

        publish()

        assert Path(clip["path"]).is_file()


class TestPublishFailures:
    def test_no_clips_is_422(self, storage, shotgrid):
        response = publish()

        assert response.status_code == 422
        assert "No recording clips" in response.json()["detail"]

    def test_recordings_that_are_not_ready_have_no_clips(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)], state="failed")

        assert publish().status_code == 422

    def test_a_clip_deleted_from_disk_is_502(self, storage, shotgrid, tmp_path):
        clip = segment(tmp_path, "100", 1)
        add_recording(storage, "rec1", [clip])
        Path(clip["path"]).unlink()

        response = publish()

        assert response.status_code == 502
        assert "no longer on disk" in response.json()["detail"]
        shotgrid.publish_transcript.assert_not_called()

    def test_a_failed_upload_is_502_and_can_be_retried(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        shotgrid.publish_recording_clip.side_effect = [RuntimeError("timeout"), "9001"]

        failed = publish()
        retried = publish()

        assert failed.status_code == 502
        assert "timeout" in failed.json()["detail"]
        assert retried.json()["clip_version_ids"] == ["9001"]
        # The row made on the first attempt is reused.
        shotgrid.publish_transcript.assert_called_once()

    def test_a_missing_recordings_field_names_the_field_and_does_not_reupload(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        shotgrid.link_recording_clip.side_effect = [
            RuntimeError("field sg_versions does not exist"),
            None,
        ]

        failed = publish()
        assert failed.status_code == 502
        assert "`sg_versions`" in failed.json()["detail"]
        stored = RecordingSession(**storage.recordings["rec1"]).segments[0]
        assert stored.published_version_id == "9001"
        assert stored.published_entity_id is None

        retried = publish()

        assert retried.json()["outcome"] == "published"
        assert shotgrid.publish_recording_clip.call_count == 1
        assert shotgrid.link_recording_clip.call_count == 2

    def test_an_uploaded_clip_is_still_linked_after_its_file_is_removed(
        self, storage, shotgrid, tmp_path
    ):
        clip = segment(tmp_path, "100", 1, published_version_id="9001")
        add_recording(storage, "rec1", [clip])
        Path(clip["path"]).unlink()

        response = publish()

        assert response.status_code == 200
        shotgrid.publish_recording_clip.assert_not_called()

    @pytest.mark.parametrize(
        "method",
        ["publish_transcript", "publish_recording_clip", "link_recording_clip"],
    )
    def test_a_provider_that_cannot_publish_recordings_is_501(
        self, storage, shotgrid, tmp_path, method
    ):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        getattr(shotgrid, method).side_effect = NotImplementedError("mock provider")

        response = publish()

        assert response.status_code == 501
        assert "mock provider" in response.json()["detail"]

    def test_is_404_when_recording_is_off(self, storage, shotgrid, monkeypatch):
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING")

        assert publish().status_code == 404
        assert client.get("/playlists/45/recordings").status_code == 404


class TestListClips:
    def test_lists_clips_by_version_with_published_state(
        self, storage, shotgrid, tmp_path
    ):
        add_recording(
            storage,
            "rec1",
            [
                segment(tmp_path, "100", 1),
                segment(tmp_path, "200", 1, start=30.0, end=75.5),
                segment(tmp_path, "100", 2),
                segment(tmp_path, "300", 1, playlist_id="46"),
            ],
        )
        publish("200")

        response = client.get("/playlists/45/recordings")

        assert response.status_code == 200
        by_version = {v["version_id"]: v["clips"] for v in response.json()}
        assert set(by_version) == {"100", "200"}
        assert [c["clip_index"] for c in by_version["100"]] == [1, 2]
        assert all(not c["published"] for c in by_version["100"])
        (clip,) = by_version["200"]
        assert clip["published"] is True
        assert clip["published_version_id"] == "9001"
        assert clip["duration"] == 45.5
        assert clip["recording_id"] == "rec1"

    def test_a_playlist_with_no_recordings_is_empty(self, storage):
        assert client.get("/playlists/45/recordings").json() == []
        assert client.get("/playlists/99/recordings").json() == []
