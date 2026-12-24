"""Tests for the WhisperLiveKit in-room provider (line mapper and stream)."""

import asyncio
import json
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import unquote_plus

import numpy as np
import pytest

from dna.models.transcription import MeetingMode
from dna.transcription_providers.transcription_provider_base import (
    UNKNOWN_SPEAKER,
    AudioStreamError,
    get_transcription_provider,
)
from dna.transcription_providers.whisperlivekit import (
    WhisperLiveKitConfig,
    WhisperLiveKitStream,
    WhisperLiveKitTranscriptionProvider,
)
from dna.transcription_providers.whisperlivekit import stream as stream_module
from dna.transcription_providers.whisperlivekit.lines import (
    LineMapper,
    SpeakerLabeler,
    parse_offset,
)
from dna.transcription_providers.whisperlivekit.stream import float32_to_s16le

STARTED = datetime(2026, 12, 13, 17, 0, 0, tzinfo=timezone.utc)


def _stamp(seconds: float) -> str:
    # The server's format: H:MM:SS.cc
    whole = int(seconds)
    cs = round((seconds - whole) * 100)
    return f"{whole // 3600}:{whole % 3600 // 60:02d}:{whole % 60:02d}.{cs:02d}"


def _line(start, end, text, speaker=1):
    return {
        "speaker": speaker,
        "text": text,
        "start": _stamp(start),
        "end": _stamp(end),
    }


def _update(*lines, diarization="", transcription=""):
    return {
        "status": "active_transcription",
        "lines": list(lines),
        "buffer_transcription": transcription,
        "buffer_diarization": diarization,
    }


class TestParseOffset:
    @pytest.mark.parametrize(
        "value, seconds",
        [
            ("0:00:03.50", 3.5),
            ("0:01:03", 63.0),
            ("1:00:00.00", 3600.0),
            (2.5, 2.5),
            ("nope", None),
            (None, None),
            (True, None),
        ],
    )
    def test_parses_the_server_formats(self, value, seconds):
        assert parse_offset(value) == seconds


class TestLineMapper:
    def test_last_line_is_pending_until_another_follows(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        confirmed, revised, pending = mapper.map(
            _update(_line(0, 2.5, " Looks good. "), _line(2.5, 4, "Next", speaker=2))
        )

        assert [s["text"] for s in confirmed] == ["Looks good."]
        assert confirmed[0]["segment_id"] == "uid:0"
        assert confirmed[0]["speaker"] == "Speaker 1"
        assert confirmed[0]["completed"] is True
        assert confirmed[0]["absolute_start_time"] == "2026-12-13T17:00:00Z"
        assert confirmed[0]["absolute_end_time"] == "2026-12-13T17:00:02.500000Z"
        assert revised == []
        assert [s["text"] for s in pending] == ["Next"]
        assert pending[0]["segment_id"] == "uid:2500"
        assert pending[0]["speaker"] == "Speaker 2"

    def test_a_silence_after_a_line_confirms_it(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        confirmed, _, pending = mapper.map(
            _update(_line(0, 2, "One."), _line(2, 8, None, speaker=-2))
        )

        assert [s["text"] for s in confirmed] == ["One."]
        assert pending == []

    def test_buffers_are_shown_with_the_line_in_progress(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        _, _, pending = mapper.map(
            _update(_line(0, 2, "So the"), diarization=" comp is", transcription=" too")
        )
        assert [s["text"] for s in pending] == ["So the comp is too"]

    def test_buffers_alone_are_pending_after_the_last_line(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        mapper.map(_update(_line(0, 2, "One."), _line(2, 8, None, speaker=-2)))
        _, _, pending = mapper.map(
            _update(
                _line(0, 2, "One."),
                _line(2, 8, None, speaker=-2),
                transcription="and then",
            )
        )
        assert [s["text"] for s in pending] == ["and then"]
        assert pending[0]["start_time"] == 2.0
        assert pending[0]["speaker"] == UNKNOWN_SPEAKER

    def test_a_new_speaker_for_the_line_in_progress_is_sent_on(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        mapper.map(_update(_line(0, 2, "Hello")))
        _, _, pending = mapper.map(_update(_line(0, 2, "Hello", speaker=2)))
        assert pending[0]["speaker"] == "Speaker 2"

    def test_full_list_resent_does_not_re_emit(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        update = _update(_line(0, 2, "One."), _line(2, 3, "Two", speaker=2))
        assert mapper.map(update) is not None
        assert mapper.map(update) is None

    def test_changed_speaker_or_text_comes_back_as_revised(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        mapper.map(_update(_line(0, 2, "One"), _line(2, 3, "Two", speaker=2)))
        confirmed, revised, _ = mapper.map(
            _update(_line(0, 2, "One.", speaker=2), _line(2, 3, "Two", speaker=2))
        )

        assert confirmed == []
        assert [(s["text"], s["speaker"]) for s in revised] == [("One.", "Speaker 2")]

    def test_without_speaker_detection_everything_is_one_speaker(self):
        mapper = LineMapper("uid", STARTED)
        confirmed, _, _ = mapper.map(
            _update(_line(0, 2, "One."), _line(2, 3, "Two", speaker=2))
        )
        assert confirmed[0]["speaker"] == UNKNOWN_SPEAKER

    def test_flush_promotes_the_line_in_progress_with_its_speaker(self):
        mapper = LineMapper("uid", STARTED, SpeakerLabeler())
        mapper.map(_update(_line(0, 2, "One."), _line(2, 3, "Two.", speaker=2)))

        promoted = mapper.flush()
        assert [(s["text"], s["speaker"]) for s in promoted] == [("Two.", "Speaker 2")]
        assert mapper.flush() == []

    def test_speaker_numbers_carry_on_across_connections(self):
        labeler = SpeakerLabeler()
        assert labeler.label("a", 1) == "Speaker 1"
        assert labeler.label("a", 2) == "Speaker 2"
        assert labeler.label("b", 1) == "Speaker 3"
        assert labeler.label("a", 1) == "Speaker 1"

    def test_detected_language_is_carried(self):
        mapper = LineMapper("uid", STARTED)
        confirmed, _, _ = mapper.map(
            _update(
                {**_line(0, 2, "Bonjour."), "detected_language": "fr"},
                _line(2, 3, "x"),
            )
        )
        assert confirmed[0]["language"] == "fr"


def test_float32_audio_becomes_s16le():
    chunk = np.array([0.0, 0.5, -1.0, 2.0], dtype="<f4").tobytes()
    out = np.frombuffer(float32_to_s16le(chunk + b"\x00"), dtype="<i2")
    assert out.tolist() == [0, 16383, -32767, 32767]


class FakeServer:
    """Stands in for one WhisperLiveKit WebSocket connection."""

    def __init__(self, pcm_input=True, finish_with=None):
        self.sent: list = []
        self.closed = False
        self.finish_with = finish_with
        self._incoming: asyncio.Queue = asyncio.Queue()
        self.push(type="config", useAudioWorklet=pcm_input, mode="full")

    @property
    def audio(self) -> list[bytes]:
        return [m for m in self.sent if m]

    def push(self, **message) -> None:
        self._incoming.put_nowait(json.dumps(message))

    def drop(self) -> None:
        self._incoming.put_nowait(None)

    async def send(self, data) -> None:
        self.sent.append(data)
        if data == b"":
            if self.finish_with is not None:
                self.push(**self.finish_with)
            self.push(type="ready_to_stop")

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self._incoming.get()
        if item is None:
            raise StopAsyncIteration
        return item

    async def close(self) -> None:
        self.closed = True


class Harness:
    def __init__(self, connections):
        self.connections = list(connections)
        self.connect_calls: list[dict] = []
        self.frames: list[tuple[list, list]] = []
        self.relabels: list[list] = []
        self.statuses: list[dict] = []

    async def connect(self, url, **kwargs):
        self.connect_calls.append({"url": url, **kwargs})
        if not self.connections:
            raise OSError("connection refused")
        return self.connections.pop(0)

    async def on_transcript(self, confirmed, pending):
        self.frames.append((confirmed, pending))

    async def on_relabel(self, segments):
        self.relabels.append(segments)

    async def on_status(self, message):
        self.statuses.append(message)

    def stream(self, **kwargs) -> WhisperLiveKitStream:
        config = WhisperLiveKitConfig(
            url="ws://wlk:8000/asr",
            api_token=kwargs.pop("api_token", None),
            speaker_detection=kwargs.pop("speaker_detection", True),
        )
        return WhisperLiveKitStream(
            session_id="s1",
            on_transcript=self.on_transcript,
            on_status=self.on_status,
            on_relabel=self.on_relabel,
            config=config,
            connect=self.connect,
            **kwargs,
        )


CHUNK = np.zeros(1600, dtype="<f4").tobytes()


async def _until(predicate, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.005)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(stream_module, "RECONNECT_DELAYS_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(stream_module, "FINISH_TIMEOUT_SECONDS", 0.5)


@pytest.mark.asyncio
class TestWhisperLiveKitStream:
    async def test_sends_pcm_and_delivers_lines(self):
        server = FakeServer()
        harness = Harness([server])
        stream = harness.stream()
        await stream.start()

        stream.feed(CHUNK)
        await _until(lambda: server.audio)
        assert len(server.audio[0]) == 3200  # 1600 samples, 16-bit

        server.push(**_update(_line(0, 2, "One."), _line(2, 3, "Two", speaker=2)))
        await _until(lambda: harness.frames)
        confirmed, pending = harness.frames[0]
        assert [(s["text"], s["speaker"]) for s in confirmed] == [("One.", "Speaker 1")]
        assert [s["text"] for s in pending] == ["Two"]
        await stream.stop()

    async def test_language_glossary_and_token_go_on_the_connection(self):
        harness = Harness([FakeServer()])
        stream = harness.stream(language="fr", hotwords="Nuke, comp", api_token="k")
        await stream.start()

        call = harness.connect_calls[0]
        assert call["url"] == "ws://wlk:8000/asr?language=fr&context=Nuke%2C+comp"
        assert call["extra_headers"] == {"Authorization": "Bearer k"}
        await stream.stop()

    async def test_long_glossary_is_cut_at_a_term(self):
        stream = Harness([]).stream(hotwords=", ".join(["term"] * 400))
        context = unquote_plus(stream._url().split("context=")[1])
        assert 900 < len(context) <= 1000 and context.endswith("term")

    async def test_stop_ends_the_audio_and_keeps_the_last_lines(self):
        final = _update(_line(0, 2, "One."), _line(2, 3, "Two.", speaker=2))
        server = FakeServer(finish_with=final)
        harness = Harness([server])
        stream = harness.stream()
        await stream.start()
        stream.feed(CHUNK)
        await _until(lambda: server.audio)

        await stream.stop()

        assert server.sent[-1] == b""
        stored = [s["text"] for confirmed, _ in harness.frames for s in confirmed]
        assert stored == ["One.", "Two."]
        assert harness.frames[-1][1] == []
        assert server.closed

    async def test_revised_lines_go_to_relabel(self):
        server = FakeServer()
        harness = Harness([server])
        stream = harness.stream()
        await stream.start()
        stream.feed(CHUNK)
        await _until(lambda: server.audio)

        server.push(**_update(_line(0, 2, "One."), _line(2, 3, "Two", speaker=2)))
        server.push(
            **_update(_line(0, 2, "One.", speaker=2), _line(2, 3, "Two", speaker=2))
        )
        await _until(lambda: harness.relabels)

        assert [s["speaker"] for s in harness.relabels[0]] == ["Speaker 2"]
        assert len(harness.frames) == 1
        await stream.stop()

    async def test_start_fails_when_the_server_is_unreachable(self):
        with pytest.raises(AudioStreamError, match="Could not reach"):
            await Harness([]).stream().start()

    async def test_start_fails_when_the_server_does_not_take_pcm(self):
        with pytest.raises(AudioStreamError, match="--pcm-input"):
            await Harness([FakeServer(pcm_input=False)]).stream().start()

    async def test_reconnects_and_renumbers_speakers(self):
        first, second = FakeServer(), FakeServer()
        harness = Harness([first, second])
        stream = harness.stream()
        await stream.start()
        stream.feed(CHUNK)
        await _until(lambda: first.audio)
        first.push(**_update(_line(0, 2, "One.")))
        await _until(lambda: harness.frames)

        first.drop()
        await _until(
            lambda: {"type": "transcriber", "status": "ready"} in harness.statuses
        )
        assert harness.statuses[0] == {"type": "transcriber", "status": "reconnecting"}
        # The line in progress when the connection dropped was kept.
        assert [s["text"] for s in harness.frames[1][0]] == ["One."]

        stream.feed(CHUNK)
        await _until(lambda: second.audio)
        second.push(**_update(_line(0, 2, "Hi."), _line(2, 3, "x")))
        await _until(lambda: len(harness.frames) >= 3)
        assert harness.frames[2][0][0]["speaker"] == "Speaker 2"
        await stream.stop()

    async def test_gives_up_when_the_server_stays_down(self):
        first = FakeServer()
        harness = Harness([first])
        stream = harness.stream()
        await stream.start()

        first.drop()
        await _until(lambda: any(s["type"] == "error" for s in harness.statuses))
        await stream.stop()

    async def test_server_error_ends_the_stream(self):
        server = FakeServer()
        harness = Harness([server])
        stream = harness.stream()
        await stream.start()

        server.push(type="error", error="model failed")
        await _until(lambda: harness.statuses)
        assert "model failed" in harness.statuses[0]["error"]
        await stream.stop()

    async def test_full_queue_drops_the_oldest_audio(self, monkeypatch):
        stream = Harness([]).stream()
        for _ in range(stream_module.MAX_QUEUED_CHUNKS + 2):
            stream.feed(CHUNK)
        assert stream.dropped_chunks == 2


@pytest.mark.asyncio
async def test_factory_and_provider_open_a_stream():
    with mock.patch.dict(
        "os.environ", {"IN_ROOM_TRANSCRIPTION_PROVIDER": "whisperlivekit"}
    ):
        provider = get_transcription_provider(MeetingMode.IN_ROOM)
    assert isinstance(provider, WhisperLiveKitTranscriptionProvider)

    async def noop(*args):
        return None

    stream = await provider.open_audio_stream(
        "s1", noop, noop, noop, language="en", hotwords="Nuke"
    )
    assert isinstance(stream, WhisperLiveKitStream)
    assert stream.language == "en" and stream.hotwords == "Nuke"
