"""Tests for a recording's sound taken from the session's live audio."""

import struct
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

from dna.events import reset_event_publisher
from dna.models.recording_session import CreateRecordingSessionRequest, TrackKind
from dna.recording import ffmpeg, live_audio
from dna.recording.live_audio import (
    LIVE_AUDIO_PART_INDEX,
    LIVE_AUDIO_TRACK_ID,
    LiveAudioCapture,
)
from dna.recording.segmenter import segment_recording
from dna.recording.service import start_recording, stop_recording
from tests.test_recording_segmenter import (
    OneRecordingStorage,
    in_review,
    make_recording,
    needs_ffmpeg,
)
from tests.test_recording_sessions import FakeStorage, make_session

T0 = datetime(2026, 10, 14, 17, 0, 0, tzinfo=timezone.utc)
SECOND = live_audio.SAMPLE_RATE * live_audio.SAMPLE_BYTES


def tone(seconds: float, level: float = 0.5) -> bytes:
    count = int(live_audio.SAMPLE_RATE * seconds)
    return struct.pack(f"<{count}f", *([level, -level] * (count // 2)))


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("DNA_RECORDING_ROOT", str(tmp_path / "root"))
    live_audio.reset_captures()
    yield
    live_audio.reset_captures()
    reset_event_publisher()


class Clock:
    """A wall clock and a monotonic clock moved by hand, together."""

    def __init__(self, at: datetime = T0) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at

    def monotonic(self) -> float:
        return self.at.timestamp()

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


def capture_at(tmp_path: Path, clock: Clock) -> LiveAudioCapture:
    return LiveAudioCapture(
        "rec1", tmp_path / "rec1.f32", T0, now=clock.now, monotonic=clock.monotonic
    )


class TestCapture:
    def test_the_first_sample_is_placed_by_when_it_arrived(self, tmp_path):
        clock = Clock()
        capture = capture_at(tmp_path, clock)
        clock.advance(2.1)  # a 100 ms chunk arriving 2.1 s in began at 2.0 s
        capture.feed(bytes(SECOND // 10))
        capture.close()

        assert capture.start == pytest.approx(2.0)
        assert capture.path.stat().st_size == SECOND // 10

    def test_audio_from_before_the_recording_starts_at_zero(self, tmp_path):
        clock = Clock()
        capture = capture_at(tmp_path, clock)
        clock.advance(0.03)
        capture.feed(bytes(SECOND // 10))

        assert capture.start == 0.0

    def test_steady_audio_is_written_as_it_is(self, tmp_path):
        clock = Clock()
        capture = capture_at(tmp_path, clock)
        for _ in range(20):
            clock.advance(0.1)
            capture.feed(bytes(SECOND // 10))
        capture.close()

        assert capture.bytes_written == 2 * SECOND

    def test_a_pause_in_the_stream_is_written_as_silence(self, tmp_path):
        clock = Clock()
        capture = capture_at(tmp_path, clock)
        clock.advance(0.1)
        capture.feed(tone(0.1))
        clock.advance(3.1)  # three seconds of nothing, then the next chunk
        capture.feed(tone(0.1))
        capture.close()

        data = capture.path.read_bytes()
        assert len(data) == pytest.approx(3.2 * SECOND, abs=SECOND // 100)
        assert len(data) % live_audio.SAMPLE_BYTES == 0
        assert data[SECOND // 10 : SECOND] == bytes(SECOND - SECOND // 10)
        assert data[-SECOND // 10 :] == tone(0.1)

    def test_a_disk_that_cannot_be_written_does_not_raise(self, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_bytes(b"")
        capture = LiveAudioCapture("rec1", blocker / "rec1.f32", T0)

        capture.feed(bytes(400))

        assert capture.bytes_written == 0


class TestRecordingLifecycle:
    async def _start(self, storage, **request):
        return await start_recording(
            storage,
            make_session(),
            CreateRecordingSessionRequest(
                source="rv", tracks=[{"id": "screen", "kind": "video"}], **request
            ),
            "ada@example.com",
        )

    async def test_live_audio_is_only_kept_when_asked_for(self):
        storage = FakeStorage()
        recording = await self._start(storage)

        live_audio.feed(recording.session_id, bytes(400))

        assert not live_audio.capturing(recording.session_id)
        assert [t.id for t in recording.tracks] == ["screen"]
        assert not live_audio.spool_path(recording.id).exists()

    async def test_a_recording_that_asks_gets_an_audio_track_and_its_sound(self):
        storage = FakeStorage()
        recording = await self._start(storage, live_audio=True)
        track = recording.tracks[-1]
        assert (track.id, track.kind) == (LIVE_AUDIO_TRACK_ID, TrackKind.AUDIO)

        live_audio.feed(recording.session_id, tone(0.5))
        live_audio.feed("another-session", tone(0.5))
        stopped = await stop_recording(storage, recording)

        assert not live_audio.capturing(recording.session_id)
        part = stopped.parts[0]
        assert part.index == LIVE_AUDIO_PART_INDEX
        assert part.track_ids == [LIVE_AUDIO_TRACK_ID]
        assert part.duration == pytest.approx(0.5)
        assert Path(part.path) == live_audio.spool_path(recording.id)
        assert Path(part.path).read_bytes() == tone(0.5)

    async def test_no_audio_arriving_leaves_the_recording_without_sound(self):
        storage = FakeStorage()
        recording = await self._start(storage, live_audio=True)

        stopped = await stop_recording(storage, recording)

        assert stopped.parts == []
        assert not live_audio.spool_path(recording.id).exists()

    async def test_a_recording_never_stopped_gives_way_to_the_next(self):
        storage = FakeStorage()
        first = await self._start(storage, live_audio=True)
        live_audio.feed(first.session_id, tone(0.1))
        # The sender vanished; DNA marks it stopped some other way.
        storage.recordings[first.id]["state"] = "failed"
        second = await self._start(storage, live_audio=True)

        live_audio.feed(second.session_id, tone(0.2))
        stopped = await stop_recording(storage, second)

        assert stopped.parts[0].duration == pytest.approx(0.2)


class TestCutCommand:
    def test_sound_from_a_separate_file_replaces_the_videos_own(self):
        command = ffmpeg.cut_command(
            Path("in.mp4"), 4.0, 5.0, Path("out.mp4"), Path("a.m4a"), 3.5
        )
        second_input = command.index("a.m4a")
        assert command[second_input - 3 : second_input] == ["-ss", "3.500", "-i"]
        assert "1:a:0" in command and "0:a:0?" not in command
        assert command[command.index("-af") + 1] == "apad"
        assert command[command.index("-t") + 1] == "5.000"

    def test_a_clip_that_begins_before_the_sound_waits_for_it(self):
        command = ffmpeg.cut_command(
            Path("in.mp4"), 0.0, 5.0, Path("out.mp4"), Path("a.m4a"), -0.25
        )
        assert command.count("-ss") == 1  # the video's only
        assert command[command.index("-af") + 1] == "adelay=250:all=1,apad"


def live_audio_part(path: Path, start: float = 0.0, duration: float = 12.0) -> dict:
    return {
        "index": LIVE_AUDIO_PART_INDEX,
        "path": str(path),
        "track_ids": [LIVE_AUDIO_TRACK_ID],
        "start": start,
        "duration": duration,
    }


def recording_with_live_audio(folder: Path, raw: Path, **audio) -> "object":
    video = make_recording(folder).parts[0].model_dump()
    video["track_ids"] = ["screen"]
    return make_recording(
        folder,
        tracks=[
            {"id": "screen", "kind": "video"},
            {"id": LIVE_AUDIO_TRACK_ID, "kind": "audio", "clock": "server"},
        ],
        parts=[live_audio_part(raw, **audio), video],
    )


class TestSegmenting:
    async def test_clips_take_their_sound_from_the_live_audio(
        self, monkeypatch, tmp_path
    ):
        raw = tmp_path / "spool" / "rec1.f32"
        raw.parent.mkdir()
        raw.write_bytes(tone(1))
        recording = recording_with_live_audio(tmp_path, raw, start=0.5)
        storage = OneRecordingStorage(recording)
        cuts = []

        async def fake_cut(source, start, duration, dest, audio=None, audio_start=0.0):
            cuts.append((source.name, start, audio.name, audio_start))

        async def fake_encode(source, sample_rate, dest):
            assert sample_rate == live_audio.SAMPLE_RATE
            dest.write_bytes(b"m4a")

        monkeypatch.setattr(ffmpeg, "cut", fake_cut)
        monkeypatch.setattr(ffmpeg, "encode_raw_audio", fake_encode)

        finished = await segment_recording(storage, recording)

        assert finished.state.value == "ready"
        kept = tmp_path / "recording_rec1_audio.m4a"
        assert kept.exists() and not raw.exists()
        sound = next(p for p in finished.parts if p.index == LIVE_AUDIO_PART_INDEX)
        assert Path(sound.path) == kept
        # Clips at 0, 4 and 9 s; the audio began 0.5 s into the recording.
        assert cuts == [
            ("full.mp4", 0.0, kept.name, -0.5),
            ("full.mp4", 4.0, kept.name, 3.5),
            ("full.mp4", 9.0, kept.name, 8.5),
        ]

    async def test_cutting_again_does_not_encode_the_audio_again(
        self, monkeypatch, tmp_path
    ):
        kept = tmp_path / "recording_rec1_audio.m4a"
        kept.write_bytes(b"m4a")
        recording = recording_with_live_audio(tmp_path, kept)
        encode = mock.AsyncMock()
        monkeypatch.setattr(ffmpeg, "encode_raw_audio", encode)
        monkeypatch.setattr(ffmpeg, "cut", mock.AsyncMock())

        await segment_recording(OneRecordingStorage(recording), recording)

        encode.assert_not_called()

    async def test_audio_that_cannot_be_encoded_is_left_out_not_fatal(
        self, monkeypatch, tmp_path
    ):
        raw = tmp_path / "rec1.f32"
        raw.write_bytes(tone(1))
        recording = recording_with_live_audio(tmp_path, raw)
        cuts = []

        async def fake_cut(source, start, duration, dest, **audio):
            cuts.append(audio)

        monkeypatch.setattr(ffmpeg, "cut", fake_cut)
        monkeypatch.setattr(
            ffmpeg,
            "encode_raw_audio",
            mock.AsyncMock(side_effect=ffmpeg.FfmpegError("bad samples")),
        )

        finished = await segment_recording(OneRecordingStorage(recording), recording)

        assert finished.state.value == "ready"
        assert cuts == [{}, {}, {}]
        assert [p.index for p in finished.parts] == [0]


def loudness(path: Path, start: float, seconds: float) -> float:
    """Peak of a file's sound over ``seconds`` from ``start``."""
    done = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", str(start), "-t", str(seconds),
            "-i", str(path), "-vn", "-f", "f32le", "-ar", "16000", "-ac", "1", "-",
        ],  # fmt: skip
        check=True,
        capture_output=True,
    )
    count = len(done.stdout) // 4
    values = struct.unpack(f"<{count}f", done.stdout[: count * 4])
    return max((abs(v) for v in values), default=0.0)


@needs_ffmpeg
class TestWithRealFfmpeg:
    async def test_silent_video_and_live_audio_become_clips_with_sound_in_step(
        self, tmp_path
    ):
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=duration=12:size=320x240:rate=24",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "full.mp4"),
            ],  # fmt: skip
            check=True,
        )
        # Sound that begins 1 s into the recording: 5 s of tone, then 4 s of
        # silence, then tone to past the end of the picture.
        raw = tmp_path / "rec1.f32"
        raw.write_bytes(tone(5) + bytes(4 * SECOND) + tone(3))
        recording = recording_with_live_audio(tmp_path, raw, start=1.0)
        recording = recording.model_copy(
            update={"events": [in_review(0, "100"), in_review(6, "200")]}
        )

        finished = await segment_recording(
            OneRecordingStorage(recording), recording.model_copy()
        )

        assert finished.state.value == "ready", finished.error
        first, second = (Path(s.path) for s in finished.segments)
        for clip in (first, second):
            info = await ffmpeg.probe(clip)
            assert info.has_video and info.has_audio
            assert info.duration == pytest.approx(6.0, abs=0.15)
        # First clip, 0-6 s: silent for its first second, then the tone.
        assert loudness(first, 0.0, 0.8) < 0.02
        assert loudness(first, 1.3, 1.0) > 0.2
        # Second clip, 6-12 s: recording seconds 6-10 are the silent stretch.
        assert loudness(second, 0.3, 3.4) < 0.02
        assert loudness(second, 4.3, 1.0) > 0.2
