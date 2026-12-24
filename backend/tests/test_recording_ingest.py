"""Tests for receiving a recording: media upload, past events, and the cut."""

import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from main import (
    _fail_interrupted_cuts,
    app,
    get_prodtrack_provider_cached,
    get_storage_provider_cached,
)

from dna.events import reset_event_publisher
from dna.models.recording_session import RecordedInReviewChange
from dna.recording import ffmpeg
from dna.recording.ingest import (
    cut_when_ready,
    log_recorded_changes,
    media_extension,
    store_media,
)
from dna.recording.service import RecordingConflictError
from tests.test_recording_sessions import SESSION_ID, FakeStorage, make_session

client = TestClient(app)

needs_ffmpeg = pytest.mark.skipif(
    not ffmpeg.ffmpeg_available(), reason="ffmpeg is not installed"
)

T0 = "2020-01-01T00:00:00Z"

# The storage of the test in progress, so start() can pin a recording's date.
_current: dict = {}


class FakeProdtrack:
    """Names project 124 and version 100; knows nothing else."""

    def get_entity(self, entity_type, entity_id, resolve_links=True):
        names = {("project", "124"): "Mako", ("version", "100"): "mk020_0010_comp_v003"}
        if (entity_type, entity_id) not in names:
            raise ValueError("not found")
        return SimpleNamespace(name=names[(entity_type, entity_id)])


@pytest.fixture(autouse=True)
def _reset():
    yield
    reset_event_publisher()
    app.dependency_overrides.clear()


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("DNA_RECORDING_ROOT", str(tmp_path / "recordings"))
    return tmp_path / "recordings"


@pytest.fixture
def storage(monkeypatch, root) -> FakeStorage:
    monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "true")
    fake = FakeStorage(make_session(name="Morning dailies"))
    _current["storage"] = fake
    app.dependency_overrides[get_storage_provider_cached] = lambda: fake
    app.dependency_overrides[get_prodtrack_provider_cached] = lambda: FakeProdtrack()
    return fake


@pytest.fixture
def fake_ffmpeg(monkeypatch):
    """Stand in for ffmpeg: every upload is 12 s of media, cuts write a stub."""
    monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: True)
    monkeypatch.setattr(
        ffmpeg, "probe", mock.AsyncMock(return_value=ffmpeg.MediaInfo(12.0, True, True))
    )

    async def cut(source, start, duration, dest):
        dest.write_bytes(b"clip")

    monkeypatch.setattr(ffmpeg, "cut", cut)


def start(**body) -> str:
    response = client.post(
        f"/sessions/{SESSION_ID}/recordings",
        json={
            "source": "rv",
            "client_started_at": T0,
            "tracks": [
                {"id": "screen", "kind": "video"},
                {"id": "mic", "kind": "audio"},
            ],
            **body,
        },
    )
    assert response.status_code == 201
    recording_id = response.json()["_id"]
    # Folder and clip names carry DNA's own date for the recording; pin it.
    _current["storage"].recordings[recording_id]["t0"] = datetime(
        2020, 1, 1, tzinfo=timezone.utc
    )
    return recording_id


def move(version_id: str, seconds: int) -> None:
    response = client.put(
        f"/sessions/{SESSION_ID}/in-review",
        json={
            "in_review_playlist_id": "45",
            "in_review_version_id": version_id,
            "occurred_at": f"2020-01-01T00:00:{seconds:02d}Z",
        },
    )
    assert response.status_code == 200


def stop(recording_id: str, seconds: int = 12):
    return client.post(
        f"/recordings/{recording_id}/stop",
        json={"occurred_at": f"2020-01-01T00:00:{seconds:02d}Z"},
    )


def upload(recording_id: str, body: bytes = b"media", index: int = 0, **params):
    return client.put(
        f"/recordings/{recording_id}/media/{index}", content=body, params=params
    )


class TestMediaExtension:
    def test_known_extensions_are_kept(self):
        assert media_extension("review.MOV") == "mov"
        assert media_extension("a/b/review.mkv") == "mkv"

    def test_anything_else_is_mp4(self):
        assert media_extension(None) == "mp4"
        assert media_extension("review") == "mp4"
        assert media_extension("review.exe") == "mp4"


class TestUpload:
    def test_stop_then_upload_cuts_the_recording(self, storage, root, fake_ffmpeg):
        recording_id = start()
        move("100", 0)
        move("200", 5)
        assert stop(recording_id).json()["state"] == "awaiting_media"

        response = upload(recording_id, filename="capture.mp4")

        assert response.status_code == 200
        recording = client.get(f"/recordings/{recording_id}").json()
        assert recording["state"] == "ready"
        assert recording["media_complete"] is True
        folder = root / "Mako" / "Morning dailies_2020-01-01"
        assert recording["folder"] == str(folder)
        names = sorted(p.name for p in folder.iterdir())
        assert names == [
            "Morning dailies_2020-01-01_000000_full.mp4",
            "mk020_0010_comp_v003_recording_2020-01-01_000000_clip01.mp4",
            "version-200_recording_2020-01-01_000000_clip01.mp4",
        ]
        assert [
            (s["version_id"], s["start"], s["end"]) for s in recording["segments"]
        ] == [
            ("100", 0.0, 5.0),
            ("200", 5.0, 12.0),
        ]

    def test_upload_then_stop_cuts_the_recording(self, storage, fake_ffmpeg):
        recording_id = start()
        move("100", 0)

        uploaded = upload(recording_id)
        assert uploaded.json()["state"] == "recording"
        assert client.get(f"/recordings/{recording_id}").json()["segments"] == []

        stop(recording_id)

        assert client.get(f"/recordings/{recording_id}").json()["state"] == "ready"

    def test_a_part_that_is_not_final_does_not_trigger_the_cut(
        self, storage, fake_ffmpeg
    ):
        recording_id = start()
        stop(recording_id)

        response = upload(recording_id, final="false")

        assert response.json()["state"] == "awaiting_media"
        assert response.json()["media_complete"] is False
        assert Path(response.json()["parts"][0]["path"]).name.endswith("_part000.mp4")

    def test_the_upload_is_stored_byte_for_byte(self, storage, fake_ffmpeg):
        recording_id = start()
        body = bytes(range(256)) * 4096

        part = upload(recording_id, body).json()["parts"][0]

        assert Path(part["path"]).read_bytes() == body
        assert part["duration"] == 12.0
        assert part["track_ids"] == ["screen", "mic"]
        assert part["start"] == 0.0

    def test_sending_a_part_again_replaces_it(self, storage, fake_ffmpeg):
        recording_id = start()
        upload(recording_id, b"first", final="false")

        parts = upload(recording_id, b"second", final="false").json()["parts"]

        assert len(parts) == 1
        assert Path(parts[0]["path"]).read_bytes() == b"second"

    def test_parts_are_kept_in_index_order(self, storage, fake_ffmpeg):
        recording_id = start()
        upload(recording_id, index=1, final="false", start=6, track_id="screen")

        parts = upload(recording_id, index=0, final="false").json()["parts"]

        assert [(p["index"], p["start"]) for p in parts] == [(0, 0.0), (1, 6.0)]
        assert parts[1]["track_ids"] == ["screen"]

    def test_a_second_recording_the_same_day_keeps_its_own_file(
        self, storage, fake_ffmpeg
    ):
        first = start(client_started_at="2020-01-01T09:00:00Z")
        client.post(f"/recordings/{first}/stop")
        second = start(client_started_at="2020-01-01T15:00:00Z")
        storage.recordings[first]["t0"] = datetime(2020, 1, 1, 9, tzinfo=timezone.utc)
        storage.recordings[second]["t0"] = datetime(2020, 1, 1, 15, tzinfo=timezone.utc)

        one = upload(first).json()["parts"][0]["path"]
        two = upload(second).json()["parts"][0]["path"]

        assert one != two
        assert Path(one).parent == Path(two).parent

    def test_an_empty_upload_is_rejected_and_leaves_no_file(self, storage, root):
        recording_id = start()

        response = upload(recording_id, b"")

        assert response.status_code == 422
        assert [p for p in root.rglob("*") if p.is_file()] == []

    def test_a_file_that_is_not_media_is_rejected_and_removed(
        self, storage, root, monkeypatch
    ):
        monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: True)
        monkeypatch.setattr(
            ffmpeg, "probe", mock.AsyncMock(side_effect=ffmpeg.FfmpegError("bad"))
        )
        recording_id = start()

        response = upload(recording_id, b"not a video")

        assert response.status_code == 422
        assert "not a media file" in response.json()["detail"]
        assert [p for p in root.rglob("*") if p.is_file()] == []
        assert client.get(f"/recordings/{recording_id}").json()["parts"] == []

    def test_without_ffmpeg_the_upload_is_kept_and_the_cut_says_why(
        self, storage, monkeypatch
    ):
        monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: False)
        recording_id = start()
        move("100", 0)
        stop(recording_id)

        response = upload(recording_id)

        assert response.status_code == 200
        recording = client.get(f"/recordings/{recording_id}").json()
        assert recording["parts"][0]["duration"] is None
        assert recording["state"] == "failed"
        assert recording["error"] == ffmpeg.FFMPEG_MISSING

    def test_an_unknown_track_is_rejected(self, storage, fake_ffmpeg):
        recording_id = start()

        response = upload(recording_id, track_id="camera")

        assert response.status_code == 422
        assert "camera" in response.json()["detail"]

    def test_media_is_refused_once_cutting_has_begun(self, storage, fake_ffmpeg):
        recording_id = start()
        stop(recording_id)
        upload(recording_id)

        assert upload(recording_id).status_code == 409

    def test_unknown_recording_is_404(self, storage):
        assert upload("nope").status_code == 404

    def test_a_project_the_tracker_cannot_name_uses_its_id(self, storage, fake_ffmpeg):
        storage.session = make_session(project_id="999", name=None)
        recording_id = start()

        folder = Path(upload(recording_id).json()["folder"])

        assert folder.parent.name == "999"
        assert folder.name == f"{SESSION_ID}_2020-01-01"

    def test_is_404_when_recording_is_off(self, storage, monkeypatch):
        recording_id = start()
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING")

        assert upload(recording_id).status_code == 404
        assert (
            client.post(
                f"/recordings/{recording_id}/events",
                json={"events": [{"version_id": "1", "occurred_at": T0}]},
            ).status_code
            == 404
        )
        assert client.post(f"/recordings/{recording_id}/segment").status_code == 404

    async def test_a_recording_removed_during_the_upload(self, storage, fake_ffmpeg):
        recording_id = start()
        recording = await storage.get_recording_session(recording_id)
        storage.recordings.clear()

        async def body():
            yield b"media"

        with pytest.raises(LookupError):
            await store_media(storage, recording, storage.session, "Mako", body())


class TestPastEvents:
    def _post(self, recording_id, *events):
        return client.post(
            f"/recordings/{recording_id}/events",
            json={
                "events": [
                    {
                        "playlist_id": "45",
                        "version_id": version_id,
                        "occurred_at": f"2020-01-01T00:00:{seconds:02d}Z",
                    }
                    for version_id, seconds in events
                ]
            },
        )

    def test_events_are_placed_on_the_senders_clock(self, storage):
        recording_id = start()

        response = self._post(recording_id, ("200", 7), ("100", 2))

        assert response.status_code == 200
        assert [
            (e["version_id"], e["session_time"], e["clock"])
            for e in response.json()["events"]
        ] == [("200", 7.0, "client"), ("100", 2.0, "client")]

    def test_the_sessions_current_in_review_is_left_alone(self, storage):
        recording_id = start()

        self._post(recording_id, ("100", 2))

        assert storage.session.in_review_version_id is None

    def test_events_can_be_added_after_stop_and_are_cut(self, storage, fake_ffmpeg):
        recording_id = start()
        stop(recording_id)
        self._post(recording_id, ("100", 0), ("200", 6))

        upload(recording_id)

        segments = client.get(f"/recordings/{recording_id}").json()["segments"]
        assert [(s["version_id"], s["start"], s["end"]) for s in segments] == [
            ("100", 0.0, 6.0),
            ("200", 6.0, 12.0),
        ]

    def test_a_cleared_in_review_has_no_playlist(self, storage):
        recording_id = start()

        response = self._post(recording_id, (None, 4))

        event = response.json()["events"][0]
        assert (event["playlist_id"], event["version_id"]) == (None, None)

    def test_without_a_client_clock_times_are_read_as_utc(self, storage):
        recording_id = client.post(
            f"/sessions/{SESSION_ID}/recordings", json={"source": "rv"}
        ).json()["_id"]
        t0 = storage.recordings[recording_id]["t0"]

        response = client.post(
            f"/recordings/{recording_id}/events",
            json={
                "events": [
                    {
                        "version_id": "100",
                        "occurred_at": t0.replace(microsecond=0).isoformat(),
                    }
                ]
            },
        )

        event = response.json()["events"][0]
        assert event["clock"] == "server"
        assert event["session_time"] == 0.0

    def test_refused_once_cutting_has_begun(self, storage, fake_ffmpeg):
        recording_id = start()
        stop(recording_id)
        upload(recording_id)

        assert self._post(recording_id, ("100", 2)).status_code == 409

    def test_an_empty_batch_is_rejected(self, storage):
        assert self._post(start()).status_code == 422

    def test_unknown_recording_is_404(self, storage):
        assert self._post("nope", ("100", 2)).status_code == 404

    async def test_a_recording_removed_meanwhile(self, storage):
        recording = await storage.get_recording_session(start())
        storage.recordings.clear()
        change = RecordedInReviewChange(
            version_id="100", occurred_at=datetime(2020, 1, 1, tzinfo=timezone.utc)
        )

        with pytest.raises(LookupError):
            await log_recorded_changes(storage, recording, [change])

    def test_the_route_reports_a_recording_removed_meanwhile(self, storage):
        recording_id = start()
        storage.append_recording_event = mock.AsyncMock(return_value=None)

        assert self._post(recording_id, ("100", 2)).status_code == 404


class TestRetry:
    def test_a_failed_cut_can_be_retried(self, storage, monkeypatch, fake_ffmpeg):
        recording_id = start()
        move("100", 0)
        stop(recording_id)
        monkeypatch.setattr(
            ffmpeg, "cut", mock.AsyncMock(side_effect=ffmpeg.FfmpegError("disk full"))
        )
        upload(recording_id)
        assert client.get(f"/recordings/{recording_id}").json()["state"] == "failed"

        async def cut(source, start, duration, dest):
            dest.write_bytes(b"clip")

        monkeypatch.setattr(ffmpeg, "cut", cut)
        response = client.post(f"/recordings/{recording_id}/segment")

        assert response.status_code == 202
        recording = client.get(f"/recordings/{recording_id}").json()
        assert recording["state"] == "ready"
        assert recording["error"] is None

    def test_only_a_failed_recording_with_media_can_be_retried(
        self, storage, fake_ffmpeg
    ):
        recording_id = start()
        assert client.post(f"/recordings/{recording_id}/segment").status_code == 409

        storage.recordings[recording_id]["state"] = "failed"
        assert client.post(f"/recordings/{recording_id}/segment").status_code == 409

    def test_unknown_recording_is_404(self, storage):
        assert client.post("/recordings/nope/segment").status_code == 404


class TestCutWhenReady:
    async def test_does_nothing_for_an_unknown_recording(self):
        storage = mock.AsyncMock()
        storage.get_recording_session.return_value = None

        await cut_when_ready(storage, FakeProdtrack(), "nope")

        storage.update_recording_session.assert_not_awaited()

    async def test_storage_failure_is_swallowed(self):
        storage = mock.AsyncMock()
        storage.get_recording_session.side_effect = RuntimeError("down")

        await cut_when_ready(storage, FakeProdtrack(), "rec1")

    async def test_losing_a_race_to_cut_is_not_an_error(self, storage, fake_ffmpeg):
        recording_id = start()
        stop(recording_id)
        storage.recordings[recording_id]["media_complete"] = True

        with mock.patch(
            "dna.recording.ingest.segment_recording",
            mock.AsyncMock(side_effect=RecordingConflictError("busy")),
        ):
            await cut_when_ready(storage, FakeProdtrack(), recording_id)


class TestInterruptedCuts:
    async def test_recordings_left_mid_cut_are_marked_failed(self):
        storage = mock.AsyncMock()
        storage.update_recording_sessions_in_state.return_value = 2

        await _fail_interrupted_cuts(storage)

        state, fields = storage.update_recording_sessions_in_state.await_args.args
        assert state == "segmenting"
        assert fields["state"] == "failed"
        assert "restart" in fields["error"]

    async def test_a_storage_failure_does_not_stop_startup(self):
        storage = mock.AsyncMock()
        storage.update_recording_sessions_in_state.side_effect = RuntimeError("down")

        await _fail_interrupted_cuts(storage)


@needs_ffmpeg
class TestEndToEndWithRealFfmpeg:
    """Start, review three versions, stop, upload a real file, get real clips."""

    def test_uploaded_file_becomes_correctly_bounded_clips(
        self, storage, root, tmp_path
    ):
        source = tmp_path / "capture.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=12:size=320x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(source),
            ],  # fmt: skip
            check=True,
        )
        recording_id = start()
        move("100", 0)
        move("200", 4)
        move("100", 9)
        stop(recording_id)

        response = upload(recording_id, source.read_bytes(), filename=source.name)

        assert response.status_code == 200
        recording = client.get(f"/recordings/{recording_id}").json()
        assert recording["state"] == "ready", recording["error"]
        assert [s["name"] for s in recording["segments"]] == [
            "mk020_0010_comp_v003_recording_2020-01-01_000000_clip01",
            "version-200_recording_2020-01-01_000000_clip01",
            "mk020_0010_comp_v003_recording_2020-01-01_000000_clip02",
        ]
        for segment, expected in zip(
            recording["segments"], [4.0, 5.0, 3.0], strict=True
        ):
            described = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "csv=p=0", segment["path"],
                ],  # fmt: skip
                check=True,
                capture_output=True,
                text=True,
            )
            assert float(described.stdout) == pytest.approx(expected, abs=0.1)
        full = Path(recording["parts"][0]["path"])
        assert full.read_bytes() == source.read_bytes()


class TestTwoRecordingsOfOneVersion:
    def test_the_second_recording_does_not_replace_the_firsts_clips(
        self, storage, fake_ffmpeg
    ):
        clips = []
        for hour in (9, 15):
            recording_id = start()
            storage.recordings[recording_id]["t0"] = datetime(
                2020, 1, 1, hour, tzinfo=timezone.utc
            )
            client.post(
                f"/recordings/{recording_id}/events",
                json={"events": [{"version_id": "100", "occurred_at": T0}]},
            )
            stop(recording_id)
            upload(recording_id)
            recording = client.get(f"/recordings/{recording_id}").json()
            clips.append(recording["segments"][0]["path"])

        assert Path(clips[0]).name.endswith("_2020-01-01_090000_clip01.mp4")
        assert Path(clips[1]).name.endswith("_2020-01-01_150000_clip01.mp4")
        assert Path(clips[0]).exists() and Path(clips[1]).exists()


class TestRecordingLocation:
    def _settings(self, storage, folder: str):
        storage.get_user_settings = mock.AsyncMock(
            return_value=SimpleNamespace(recording_folder=folder)
        )

    def test_config_reports_the_root(self, storage, root):
        response = client.get("/recording/config")

        assert response.status_code == 200
        assert response.json() == {"root": str(root.resolve()), "allow_any_path": False}

    def test_config_is_404_when_recording_is_off(self, storage, monkeypatch):
        monkeypatch.delenv("DNA_ENABLE_AV_RECORDING")

        assert client.get("/recording/config").status_code == 404

    def test_recordings_go_in_the_starters_chosen_folder(
        self, storage, root, fake_ffmpeg
    ):
        self._settings(storage, "ada")
        recording_id = start()

        folder = Path(upload(recording_id).json()["folder"])

        assert folder == root.resolve() / "ada" / "Mako" / "Morning dailies_2020-01-01"
        storage.get_user_settings.assert_awaited_once_with("anonymous@localhost")

    def test_a_setting_that_is_no_longer_allowed_falls_back_to_the_root(
        self, storage, root, fake_ffmpeg
    ):
        self._settings(storage, "/etc")
        recording_id = start()

        folder = Path(upload(recording_id).json()["folder"])

        assert folder.is_relative_to(root.resolve())

    def test_no_settings_means_the_root(self, storage, root, fake_ffmpeg):
        storage.get_user_settings = mock.AsyncMock(return_value=None)
        recording_id = start()

        folder = Path(upload(recording_id).json()["folder"])

        assert folder == root.resolve() / "Mako" / "Morning dailies_2020-01-01"

    def test_later_parts_stay_in_the_recordings_folder(
        self, storage, root, fake_ffmpeg
    ):
        self._settings(storage, "ada")
        recording_id = start()
        first = upload(recording_id, final="false").json()["folder"]
        self._settings(storage, "elsewhere")

        second = upload(recording_id, index=1, final="false").json()["folder"]

        assert second == first
