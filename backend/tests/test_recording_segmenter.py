"""Tests for cutting a recording into clips, with and without real ffmpeg."""

import asyncio
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import pytest

from dna.events import reset_event_publisher
from dna.models.recording_session import RecordingSession, RecordingState
from dna.recording import ffmpeg
from dna.recording.segmenter import min_span_seconds, segment_recording
from dna.recording.service import RecordingConflictError

needs_ffmpeg = pytest.mark.skipif(
    not ffmpeg.ffmpeg_available(), reason="ffmpeg is not installed"
)


@pytest.fixture(autouse=True)
def _reset():
    yield
    reset_event_publisher()


def in_review(session_time: float, version_id) -> dict:
    return {
        "session_time": session_time,
        "playlist_id": "45" if version_id else None,
        "version_id": version_id,
        "clock": "server",
        "source_time": session_time,
        "received_at": datetime(2026, 10, 14, tzinfo=timezone.utc),
    }


def make_recording(media_folder: Path, **overrides) -> RecordingSession:
    data = {
        "_id": "rec1",
        "session_id": "s1",
        "source": "fake",
        "state": "awaiting_media",
        "t0": datetime(2026, 10, 14, 17, 0, 0, tzinfo=timezone.utc),
        "started_by": "ada@example.com",
        "tracks": [
            {"id": "screen", "kind": "video"},
            {"id": "mic", "kind": "audio"},
        ],
        "parts": [
            {
                "index": 0,
                "path": str(media_folder / "full.mp4"),
                "track_ids": ["screen", "mic"],
                "start": 0.0,
                "duration": 12.0,
            }
        ],
        "events": [in_review(0, "100"), in_review(4, "200"), in_review(9, "100")],
        "duration": 12.0,
        "folder": str(media_folder),
    }
    data.update(overrides)
    return RecordingSession(**data)


class OneRecordingStorage:
    """Holds the single recording under test."""

    def __init__(self, recording: RecordingSession) -> None:
        self.doc = recording.model_dump(by_alias=True)
        self.states: list[str] = []

    async def update_recording_session(self, recording_id, fields):
        self.doc.update(fields)
        if "state" in fields:
            self.states.append(fields["state"])
        return RecordingSession(**self.doc)


@pytest.fixture
def cuts(monkeypatch):
    """Replace ffmpeg.cut with a recorder of (source name, start, duration, dest)."""
    made: list[tuple[str, float, float, str]] = []

    async def fake_cut(source, start, duration, dest):
        made.append((source.name, start, duration, dest.name))

    monkeypatch.setattr(ffmpeg, "cut", fake_cut)
    return made


class TestMinSpanSeconds:
    def test_default(self, monkeypatch):
        monkeypatch.delenv("DNA_RECORDING_MIN_CLIP_SECONDS", raising=False)
        assert min_span_seconds() == 2.0

    def test_from_the_environment(self, monkeypatch):
        monkeypatch.setenv("DNA_RECORDING_MIN_CLIP_SECONDS", "0.5")
        assert min_span_seconds() == 0.5

    @pytest.mark.parametrize("raw", ["soon", "-1"])
    def test_nonsense_falls_back_to_the_default(self, monkeypatch, raw):
        monkeypatch.setenv("DNA_RECORDING_MIN_CLIP_SECONDS", raw)
        assert min_span_seconds() == 2.0


class TestSegmentRecording:
    async def test_cuts_one_clip_per_visit_and_becomes_ready(self, tmp_path, cuts):
        recording = make_recording(tmp_path)
        storage = OneRecordingStorage(recording)

        result = await segment_recording(
            storage, recording, {"100": "mk020_0010_comp_v003"}
        )

        assert result.state == RecordingState.READY
        assert storage.states == ["segmenting", "ready"]
        assert cuts == [
            (
                "full.mp4",
                0.0,
                4.0,
                "mk020_0010_comp_v003_recording_2026-10-14_170000_clip01.mp4",
            ),
            (
                "full.mp4",
                4.0,
                5.0,
                "version-200_recording_2026-10-14_170000_clip01.mp4",
            ),
            (
                "full.mp4",
                9.0,
                3.0,
                "mk020_0010_comp_v003_recording_2026-10-14_170000_clip02.mp4",
            ),
        ]
        assert [
            (s.version_id, s.clip_index, s.start, s.end) for s in result.segments
        ] == [
            ("100", 1, 0.0, 4.0),
            ("200", 1, 4.0, 9.0),
            ("100", 2, 9.0, 12.0),
        ]
        first = result.segments[0]
        assert first.name == "mk020_0010_comp_v003_recording_2026-10-14_170000_clip01"
        assert Path(first.path) == tmp_path / f"{first.name}.mp4"

    async def test_a_part_that_starts_late_shifts_the_cut(self, tmp_path, cuts):
        recording = make_recording(
            tmp_path,
            parts=[
                {
                    "index": 0,
                    "path": str(tmp_path / "full.mp4"),
                    "track_ids": ["screen"],
                    "start": 3.0,
                    "duration": 9.0,
                }
            ],
            events=[in_review(4, "200")],
        )

        await segment_recording(OneRecordingStorage(recording), recording)

        assert cuts[0][1:3] == (1.0, 8.0)

    async def test_media_that_starts_a_moment_late_trims_the_first_clip(
        self, tmp_path, cuts
    ):
        """A sender announces the recording before its first frame exists."""
        recording = make_recording(
            tmp_path,
            parts=[
                {
                    "index": 0,
                    "path": str(tmp_path / "full.mp4"),
                    "track_ids": ["screen"],
                    "start": 0.212,
                    "duration": 11.788,
                }
            ],
        )

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.READY, result.error
        # Version 100 was in review from 0 to 4: cut from the file's first frame.
        assert cuts[0][1:3] == (0.0, pytest.approx(3.788))
        assert result.segments[0].start == 0.212
        assert result.segments[0].end == 4.0
        # Later clips are placed against the late start as before.
        assert cuts[1][1:3] == (pytest.approx(3.788), 5.0)

    async def test_media_that_starts_too_late_still_fails(self, tmp_path, cuts):
        recording = make_recording(
            tmp_path,
            parts=[
                {
                    "index": 0,
                    "path": str(tmp_path / "full.mp4"),
                    "track_ids": ["screen"],
                    "start": 2.5,
                    "duration": 9.5,
                }
            ],
        )

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.FAILED
        assert "no media" in result.error

    async def test_media_shorter_than_the_recording_limits_the_last_clip(
        self, tmp_path, cuts
    ):
        recording = make_recording(tmp_path, duration=30.0)

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.segments[-1].end == 12.0

    async def test_an_unmeasured_part_is_probed(self, tmp_path, cuts, monkeypatch):
        part = {
            "index": 0,
            "path": str(tmp_path / "full.mp4"),
            "track_ids": ["screen"],
            "start": 0.0,
        }
        recording = make_recording(tmp_path, parts=[part], duration=None)
        monkeypatch.setattr(
            ffmpeg,
            "probe",
            mock.AsyncMock(return_value=ffmpeg.MediaInfo(11.5, True, False)),
        )

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.segments[-1].end == 11.5

    async def test_a_failed_recording_can_be_cut_again(self, tmp_path, cuts):
        recording = make_recording(tmp_path, state="failed", error="ffmpeg missing")
        storage = OneRecordingStorage(recording)

        result = await segment_recording(storage, recording)

        assert result.state == RecordingState.READY
        assert result.error is None

    @pytest.mark.parametrize("state", ["recording", "ready", "segmenting"])
    async def test_other_states_cannot_be_cut(self, tmp_path, state):
        recording = make_recording(tmp_path, state=state)

        with pytest.raises(RecordingConflictError):
            await segment_recording(OneRecordingStorage(recording), recording)

    @pytest.mark.parametrize(
        "overrides, message",
        [
            ({"folder": None}, "no media"),
            ({"parts": []}, "no video"),
            (
                {"tracks": [{"id": "mic", "kind": "audio"}]},
                "no video",
            ),
        ],
    )
    async def test_no_media_fails_with_a_reason(
        self, tmp_path, cuts, overrides, message
    ):
        recording = make_recording(tmp_path, **overrides)
        storage = OneRecordingStorage(recording)

        result = await segment_recording(storage, recording)

        assert result.state == RecordingState.FAILED
        assert message in result.error
        assert cuts == []

    async def test_a_gap_in_the_media_fails(self, tmp_path, cuts):
        recording = make_recording(
            tmp_path,
            parts=[
                {
                    "index": 0,
                    "path": str(tmp_path / "a.mp4"),
                    "track_ids": ["screen"],
                    "start": 6.0,
                    "duration": 6.0,
                }
            ],
        )

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.FAILED
        assert "no media" in result.error

    async def test_a_clip_across_two_files_fails(self, tmp_path, cuts):
        halves = [
            {
                "index": i,
                "path": str(tmp_path / f"{i}.mp4"),
                "track_ids": ["screen"],
                "start": i * 6.0,
                "duration": 6.0,
            }
            for i in range(2)
        ]
        recording = make_recording(tmp_path, parts=halves)

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.FAILED
        assert "two media files" in result.error

    async def test_missing_ffmpeg_fails_with_install_advice(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: False)
        recording = make_recording(tmp_path)

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.FAILED
        assert result.error == ffmpeg.FFMPEG_MISSING

    async def test_an_unexpected_error_fails_without_leaking_details(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            ffmpeg, "cut", mock.AsyncMock(side_effect=RuntimeError("/secret/path"))
        )
        recording = make_recording(tmp_path)

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.FAILED
        assert "secret" not in result.error

    async def test_a_recording_that_vanished(self, tmp_path):
        recording = make_recording(tmp_path)
        storage = mock.AsyncMock()
        storage.update_recording_session.return_value = None

        with pytest.raises(LookupError):
            await segment_recording(storage, recording)

    async def test_a_recording_that_vanished_while_cutting(self, tmp_path, cuts):
        recording = make_recording(tmp_path)
        storage = mock.AsyncMock()
        storage.update_recording_session.side_effect = [
            recording.model_copy(update={"state": RecordingState.SEGMENTING}),
            None,
        ]

        with pytest.raises(LookupError):
            await segment_recording(storage, recording)


class TestFfmpegWrapper:
    async def test_missing_ffmpeg_is_reported(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ffmpeg.shutil, "which", lambda name: None)

        assert ffmpeg.ffmpeg_available() is False
        with pytest.raises(ffmpeg.FfmpegError, match="ffmpeg was not found"):
            await ffmpeg.probe(tmp_path / "x.mp4")

    def test_cut_command_seeks_before_the_input_and_reencodes(self):
        command = ffmpeg.cut_command(Path("in.mp4"), 4.0, 5.25, Path("out.mp4"))

        assert command.index("-ss") < command.index("-i")
        assert command[command.index("-ss") + 1] == "4.000"
        assert command[command.index("-t") + 1] == "5.250"
        assert command[command.index("-c:v") + 1] == "libx264"
        assert "0:a:0?" in command
        assert command[-1] == "out.mp4"

    async def test_a_failed_cut_leaves_no_file(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ffmpeg, "ffmpeg_available", lambda: True)

        async def failing(*command, **kwargs):
            Path(command[-1]).write_bytes(b"half a clip")
            process = mock.MagicMock(returncode=1)
            process.communicate = mock.AsyncMock(return_value=(b"", b"bad input"))
            return process

        monkeypatch.setattr(asyncio, "create_subprocess_exec", failing)
        dest = tmp_path / "clips" / "out.mp4"

        with pytest.raises(ffmpeg.FfmpegError, match="bad input"):
            await ffmpeg.cut(tmp_path / "in.mp4", 0, 1, dest)

        assert list(dest.parent.iterdir()) == []

    async def test_unreadable_probe_output(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ffmpeg, "_run", mock.AsyncMock(return_value=b"{}"))

        with pytest.raises(ffmpeg.FfmpegError, match="media information"):
            await ffmpeg.probe(tmp_path / "x.mp4")


@needs_ffmpeg
class TestWithRealFfmpeg:
    """End to end against a generated clip: are the cuts where they should be?"""

    @pytest.fixture(scope="class")
    def source(self, tmp_path_factory) -> Path:
        folder = tmp_path_factory.mktemp("recording")
        path = folder / "full.mp4"
        # 12 s of test pattern at an odd width, with a tone for audio.
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=12:size=321x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                "-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "aac",
                str(path),
            ],  # fmt: skip
            check=True,
        )
        return path

    async def test_probe(self, source):
        info = await ffmpeg.probe(source)

        assert info.duration == pytest.approx(12.0, abs=0.1)
        assert info.has_video and info.has_audio

    async def test_clips_have_the_right_length_video_and_audio(self, source):
        recording = make_recording(source.parent)

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.READY, result.error
        one_frame = 1 / 24
        for segment, expected in zip(result.segments, [4.0, 5.0, 3.0], strict=True):
            info = await ffmpeg.probe(Path(segment.path))
            # AAC pads audio by up to a couple of frames of its own.
            assert info.duration == pytest.approx(expected, abs=one_frame + 0.05)
            assert info.has_video and info.has_audio
        leftovers = [p.name for p in source.parent.iterdir() if "partial" in p.name]
        assert leftovers == []

    async def test_clips_are_h264_yuv420p_with_even_dimensions(self, source):
        recording = make_recording(source.parent, events=[in_review(0, "100")])
        result = await segment_recording(OneRecordingStorage(recording), recording)

        described = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,pix_fmt,width,height",
                "-of", "csv=p=0", result.segments[0].path,
            ],  # fmt: skip
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        assert described == "h264,320,240,yuv420p"

    async def test_a_video_only_source(self, tmp_path):
        source = tmp_path / "full.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=4:size=320x240:rate=24",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
            ],  # fmt: skip
            check=True,
        )
        recording = make_recording(tmp_path, events=[in_review(0, "100")], duration=4.0)
        recording.parts[0].duration = 4.0

        result = await segment_recording(OneRecordingStorage(recording), recording)

        assert result.state == RecordingState.READY, result.error
        info = await ffmpeg.probe(Path(result.segments[0].path))
        assert info.has_video and not info.has_audio
