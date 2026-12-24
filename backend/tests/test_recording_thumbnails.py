"""Tests for recording clip thumbnails."""

import subprocess

import pytest
from fastapi.testclient import TestClient
from main import app, get_storage_provider_cached

from dna.recording import ffmpeg
from tests.test_recording_publish import (
    AUTH,
    PublishStorage,
    add_recording,
    segment,
)

client = TestClient(app)

needs_ffmpeg = pytest.mark.skipif(
    not ffmpeg.ffmpeg_available(), reason="ffmpeg is not installed"
)


def get_thumbnail(version_id="100", clip_index=1, recording_id="rec1"):
    return client.get(
        f"/recordings/{recording_id}/clips/{version_id}/{clip_index}/thumbnail",
        headers=AUTH,
    )


@pytest.fixture(autouse=True)
def _reset():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def storage(monkeypatch) -> PublishStorage:
    monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "true")
    fake = PublishStorage()
    app.dependency_overrides[get_storage_provider_cached] = lambda: fake
    return fake


@pytest.fixture
def frames(monkeypatch):
    """Replace ffmpeg with a fake that writes a file; lists what was asked."""
    asked = []

    async def fake_thumbnail(source, at, dest):
        asked.append((source.name, at, dest.name))
        dest.write_bytes(b"jpeg")

    monkeypatch.setattr(ffmpeg, "thumbnail", fake_thumbnail)
    return asked


class TestThumbnailRoute:
    def test_makes_the_middle_frame_beside_the_clip(self, storage, tmp_path, frames):
        clip = segment(tmp_path, "100", 1, start=10.0, end=40.0)
        add_recording(storage, "rec1", [clip])

        response = get_thumbnail()

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        assert response.content == b"jpeg"
        assert frames == [(f"{clip['name']}.mp4", 15.0, f"{clip['name']}.jpg")]

    def test_an_existing_thumbnail_is_reused(self, storage, tmp_path, frames):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])

        get_thumbnail()
        get_thumbnail()

        assert len(frames) == 1

    def test_picks_the_clip_by_version_and_visit(self, storage, tmp_path, frames):
        add_recording(
            storage,
            "rec1",
            [
                segment(tmp_path, "100", 1),
                segment(tmp_path, "200", 1),
                segment(tmp_path, "100", 2),
            ],
        )

        assert get_thumbnail("100", 2).status_code == 200
        assert frames[0][0].endswith(
            "version-100_recording_2026-10-14_170000_clip02.mp4"
        )

    def test_unknown_recording_or_clip_is_not_found(self, storage, tmp_path, frames):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])

        assert get_thumbnail(recording_id="nope").status_code == 404
        assert get_thumbnail("999").status_code == 404
        assert get_thumbnail("100", 2).status_code == 404
        assert get_thumbnail("100", 0).status_code == 422
        assert frames == []

    def test_a_clip_whose_file_is_gone_is_not_found(self, storage, tmp_path, frames):
        clip = segment(tmp_path, "100", 1)
        add_recording(storage, "rec1", [clip])
        (tmp_path / f"{clip['name']}.mp4").unlink()

        assert get_thumbnail().status_code == 404

    def test_missing_ffmpeg_is_unavailable(self, storage, tmp_path, monkeypatch):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: False)

        response = get_thumbnail()

        assert response.status_code == 503
        assert "ffmpeg was not found" in response.json()["detail"]

    def test_hidden_when_recording_is_off(self, storage, tmp_path, monkeypatch, frames):
        add_recording(storage, "rec1", [segment(tmp_path, "100", 1)])
        monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "false")

        assert get_thumbnail().status_code == 404


class TestThumbnailCommand:
    def test_seeks_before_the_input_and_writes_one_small_jpeg(self, tmp_path):
        command = ffmpeg.thumbnail_command(tmp_path / "a.mp4", 1.5, tmp_path / "a.jpg")

        assert command.index("-ss") < command.index("-i")
        assert command[command.index("-ss") + 1] == "1.500"
        assert command[command.index("-frames:v") + 1] == "1"
        assert command[command.index("-vf") + 1] == "scale=320:-2"

    async def test_nothing_written_is_an_error(self, tmp_path, monkeypatch):
        async def writes_nothing(*command):
            return b""

        monkeypatch.setattr(ffmpeg, "_run", writes_nothing)

        with pytest.raises(ffmpeg.FfmpegError, match="No frame"):
            await ffmpeg.thumbnail(tmp_path / "a.mp4", 99.0, tmp_path / "a.jpg")
        assert list(tmp_path.iterdir()) == []


@needs_ffmpeg
class TestWithRealFfmpeg:
    async def test_writes_a_320_wide_jpeg(self, tmp_path):
        source = tmp_path / "clip.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=2:size=642x360:rate=24",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(source),
            ],  # fmt: skip
            check=True,
        )
        dest = tmp_path / "clip.jpg"

        await ffmpeg.thumbnail(source, 1.0, dest)

        assert dest.read_bytes()[:2] == b"\xff\xd8"
        size = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "stream=width,height",
                "-of", "csv=p=0", str(dest),
            ],  # fmt: skip
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert size == "320,180"
