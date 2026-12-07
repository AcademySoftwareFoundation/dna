"""Tests for the in-room segment mapper and the WhisperLive relay."""

import asyncio
import json
from datetime import datetime, timezone

import pytest

from dna.transcription_providers.whisperlive import relay as relay_module
from dna.transcription_providers.whisperlive.relay import (
    InRoomRelay,
    InRoomRelayError,
    WhisperLiveConfig,
)
from dna.transcription_providers.whisperlive.segments import (
    IN_ROOM_SPEAKER,
    SegmentMapper,
    SpeakerLabeler,
)

STARTED = datetime(2026, 12, 5, 17, 0, 0, tzinfo=timezone.utc)


def _seg(start, end, text, completed=False, speaker=None):
    # WhisperLive formats times as strings with three decimals.
    seg = {
        "start": f"{start:.3f}",
        "end": f"{end:.3f}",
        "text": text,
        "completed": completed,
    }
    if speaker is not None:
        seg["speaker"] = speaker
    return seg


class TestSegmentMapper:
    def test_splits_completed_from_in_progress(self):
        mapper = SegmentMapper("uid", STARTED)
        confirmed, pending = mapper.map(
            [_seg(0, 2.5, " Looks good. ", completed=True), _seg(2.5, 4, "Next")]
        )

        assert [s["text"] for s in confirmed] == ["Looks good."]
        assert confirmed[0]["segment_id"] == "uid:0"
        assert confirmed[0]["completed"] is True
        assert confirmed[0]["speaker"] == IN_ROOM_SPEAKER
        assert confirmed[0]["absolute_start_time"] == "2026-12-05T17:00:00Z"
        assert confirmed[0]["absolute_end_time"] == "2026-12-05T17:00:02.500000Z"
        assert [s["text"] for s in pending] == ["Next"]
        assert pending[0]["segment_id"] == "uid:2500"
        assert "completed" not in pending[0]

    def test_resent_window_does_not_re_emit_completed_segments(self):
        mapper = SegmentMapper("uid", STARTED)
        mapper.map([_seg(0, 2, "One.", completed=True), _seg(2, 3, "Tw")])
        confirmed, pending = mapper.map(
            [
                _seg(0, 2, "One.", completed=True),
                _seg(2, 4, "Two.", completed=True),
                _seg(4, 5, "Thr"),
            ]
        )

        assert [s["text"] for s in confirmed] == ["Two."]
        assert [s["text"] for s in pending] == ["Thr"]

    def test_completed_segment_is_re_emitted_when_its_text_changes(self):
        mapper = SegmentMapper("uid", STARTED)
        mapper.map([_seg(0, 2, "One", completed=True)])
        confirmed, _ = mapper.map([_seg(0, 2, "One.", completed=True)])

        assert [s["text"] for s in confirmed] == ["One."]

    def test_unchanged_message_maps_to_nothing(self):
        mapper = SegmentMapper("uid", STARTED)
        message = [_seg(0, 2, "One.", completed=True), _seg(2, 3, "Two")]
        assert mapper.map(message) is not None
        assert mapper.map(message) is None

    def test_pending_text_that_clears_is_still_reported(self):
        mapper = SegmentMapper("uid", STARTED)
        mapper.map([_seg(0, 1, "Hm")])
        assert mapper.map([]) == ([], [])

    def test_skips_blank_and_malformed_segments(self):
        mapper = SegmentMapper("uid", STARTED)
        confirmed, pending = mapper.map(
            [
                _seg(0, 1, "   ", completed=True),
                {"start": "oops", "end": "1.000", "text": "x", "completed": True},
                "not a segment",
                _seg(1, 2, "Kept.", completed=True),
            ]
        )
        assert [s["text"] for s in confirmed] == ["Kept."]
        assert pending == []

    def test_flush_promotes_the_sentence_in_progress_once(self):
        mapper = SegmentMapper("uid", STARTED)
        mapper.map([_seg(0, 2, "One.", completed=True), _seg(2, 3, "and the last")])

        promoted = mapper.flush()

        assert [s["text"] for s in promoted] == ["and the last"]
        assert promoted[0]["completed"] is True
        assert mapper.flush() == []

    def test_carries_the_detected_language(self):
        mapper = SegmentMapper("uid", STARTED)
        mapper.language = "fr"
        confirmed, _ = mapper.map([_seg(0, 1, "Bonjour.", completed=True)])
        assert confirmed[0]["language"] == "fr"


class TestSpeakerLabels:
    def test_voices_are_numbered_in_order_of_first_appearance(self):
        mapper = SegmentMapper("u1", STARTED, SpeakerLabeler())
        confirmed, _ = mapper.map(
            [
                _seg(0, 2, "Lighting works.", completed=True, speaker="SPEAKER_01"),
                _seg(2, 4, "Rim is hot.", completed=True, speaker="SPEAKER_00"),
                _seg(4, 6, "Half a stop.", completed=True, speaker="SPEAKER_01"),
            ]
        )
        assert [s["speaker"] for s in confirmed] == [
            "Speaker 1",
            "Speaker 2",
            "Speaker 1",
        ]

    def test_without_detection_everything_is_the_generic_speaker(self):
        mapper = SegmentMapper("u1", STARTED)
        confirmed, _ = mapper.map(
            [_seg(0, 2, "Hello.", completed=True, speaker="SPEAKER_00")]
        )
        assert confirmed[0]["speaker"] == IN_ROOM_SPEAKER

    def test_unlabelled_segment_takes_the_previous_speaker(self):
        mapper = SegmentMapper("u1", STARTED, SpeakerLabeler())
        confirmed, _ = mapper.map(
            [
                _seg(0, 0.2, "Yeah.", completed=True),
                _seg(1, 3, "Lighting works.", completed=True, speaker="SPEAKER_00"),
                _seg(3, 3.2, "Okay.", completed=True),
            ]
        )
        # Nobody identified yet for the first one, so it stays generic.
        assert [s["speaker"] for s in confirmed] == [
            IN_ROOM_SPEAKER,
            "Speaker 1",
            "Speaker 1",
        ]

    def test_in_progress_text_is_generic_until_it_completes(self):
        mapper = SegmentMapper("u1", STARTED, SpeakerLabeler())
        mapper.map([_seg(0, 2, "First.", completed=True, speaker="SPEAKER_00")])
        _, pending = mapper.map([_seg(2, 3, "And then")])
        assert pending[0]["speaker"] == IN_ROOM_SPEAKER

    def test_flush_leaves_unfinished_text_with_the_generic_speaker(self):
        mapper = SegmentMapper("u1", STARTED, SpeakerLabeler())
        mapper.map(
            [
                _seg(0, 2, "First.", completed=True, speaker="SPEAKER_00"),
                _seg(2, 3, "and one more thing"),
            ]
        )
        assert [s["speaker"] for s in mapper.flush()] == [IN_ROOM_SPEAKER]

    def test_reworded_segment_keeps_its_speaker(self):
        mapper = SegmentMapper("u1", STARTED, SpeakerLabeler())
        mapper.map([_seg(0, 2, "Looks god.", completed=True, speaker="SPEAKER_00")])
        confirmed, _ = mapper.map(
            [_seg(0, 2, "Looks good.", completed=True, speaker="SPEAKER_01")]
        )
        assert confirmed[0]["speaker"] == "Speaker 1"

    def test_numbering_carries_on_across_connections(self):
        labeler = SpeakerLabeler()
        first = SegmentMapper("u1", STARTED, labeler)
        second = SegmentMapper("u2", STARTED, labeler)
        a, _ = first.map([_seg(0, 2, "One.", completed=True, speaker="SPEAKER_00")])
        # WhisperLive restarts at SPEAKER_00 on a new connection, and it may
        # be someone else, so it must not reuse "Speaker 1".
        b, _ = second.map([_seg(0, 2, "Two.", completed=True, speaker="SPEAKER_00")])
        assert (a[0]["speaker"], b[0]["speaker"]) == ("Speaker 1", "Speaker 2")


class FakeWhisperLive:
    """Stands in for one WhisperLive WebSocket connection."""

    def __init__(self, auto_ready=True):
        self.sent: list = []
        self.closed = False
        self.auto_ready = auto_ready
        self._incoming: asyncio.Queue = asyncio.Queue()

    @property
    def options(self) -> dict:
        return json.loads(self.sent[0])

    @property
    def audio(self) -> list[bytes]:
        return [m for m in self.sent if isinstance(m, bytes)]

    def push(self, **message) -> None:
        self._incoming.put_nowait(json.dumps({"uid": self.options["uid"], **message}))

    def drop(self) -> None:
        self._incoming.put_nowait(None)

    async def send(self, data) -> None:
        self.sent.append(data)
        if len(self.sent) == 1 and self.auto_ready:
            self.push(message="SERVER_READY", backend="faster_whisper")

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
        self.opened: list = []
        self.connect_kwargs: list[dict] = []
        self.frames: list[tuple[list, list]] = []
        self.statuses: list[dict] = []

    async def connect(self, url, **kwargs):
        self.connect_kwargs.append({"url": url, **kwargs})
        if not self.connections:
            raise OSError("connection refused")
        conn = self.connections.pop(0)
        if isinstance(conn, Exception):
            raise conn
        self.opened.append(conn)
        return conn

    async def on_transcript(self, confirmed, pending):
        self.frames.append((confirmed, pending))

    async def on_status(self, message):
        self.statuses.append(message)

    def relay(self, speaker_detection=False, **kwargs) -> InRoomRelay:
        return InRoomRelay(
            session_id="s1",
            on_transcript=self.on_transcript,
            on_status=self.on_status,
            config=WhisperLiveConfig(
                url="ws://wl:9090",
                model="small",
                api_key=None,
                speaker_detection=speaker_detection,
                speaker_threshold=None,
            ),
            connect=self.connect,
            **kwargs,
        )


async def _until(predicate, timeout=1.0):
    async def wait():
        while not predicate():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(wait(), timeout)


@pytest.fixture(autouse=True)
def _fast_reconnects(monkeypatch):
    monkeypatch.setattr(relay_module, "RECONNECT_DELAYS_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(relay_module, "DRAIN_QUIET_SECONDS", 0.0)
    monkeypatch.setattr(relay_module, "DRAIN_MAX_SECONDS", 0.0)


class TestInRoomRelay:
    async def test_handshake_then_audio_then_segments(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay(language="en")

        await relay.start()
        assert wl.options == {
            "uid": wl.options["uid"],
            "language": "en",
            "task": "transcribe",
            "model": "small",
            "use_vad": True,
            "audio_format": "float32",
        }
        assert wl.options["uid"].startswith("dna-s1-")

        relay.feed(b"\x00" * 6400)
        relay.feed(b"\x01" * 6400)
        await _until(lambda: len(wl.audio) == 2)
        assert wl.audio == [b"\x00" * 6400, b"\x01" * 6400]

        wl.push(segments=[_seg(0, 2, "Looks good.", completed=True), _seg(2, 3, "Ne")])
        await _until(lambda: len(h.frames) == 1)
        confirmed, pending = h.frames[0]
        assert [s["text"] for s in confirmed] == ["Looks good."]
        assert confirmed[0]["language"] == "en"
        assert [s["text"] for s in pending] == ["Ne"]

        await relay.stop()
        assert wl.closed is True

    async def test_stop_keeps_the_sentence_in_progress(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay()
        await relay.start()
        relay.feed(b"\x00" * 4)
        await _until(lambda: len(wl.audio) == 1)
        wl.push(segments=[_seg(0, 2, "still talking")])
        await _until(lambda: len(h.frames) == 1)

        await relay.stop()

        confirmed, pending = h.frames[-1]
        assert [s["text"] for s in confirmed] == ["still talking"]
        assert confirmed[0]["completed"] is True
        assert pending == []

    async def test_stop_waits_for_results_still_on_their_way(self, monkeypatch):
        monkeypatch.setattr(relay_module, "DRAIN_QUIET_SECONDS", 0.15)
        monkeypatch.setattr(relay_module, "DRAIN_MAX_SECONDS", 2.0)
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay()
        await relay.start()
        relay.feed(b"\x00" * 4)
        await _until(lambda: len(wl.audio) == 1)

        stopping = asyncio.create_task(relay.stop())
        await asyncio.sleep(0.05)
        # Audio offered after Stop is not accepted...
        relay.feed(b"\x01" * 4)
        # ...but the transcriber's answer to earlier audio still lands.
        wl.push(segments=[_seg(0, 2, "the last thing said.", completed=True)])
        await stopping

        assert len(wl.audio) == 1
        assert [s["text"] for s in h.frames[0][0]] == ["the last thing said."]
        assert wl.closed is True

    async def test_stop_does_not_wait_past_the_drain_limit(self, monkeypatch):
        monkeypatch.setattr(relay_module, "DRAIN_QUIET_SECONDS", 5.0)
        monkeypatch.setattr(relay_module, "DRAIN_MAX_SECONDS", 0.1)
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay()
        await relay.start()
        relay.feed(b"\x00" * 4)
        await _until(lambda: len(wl.audio) == 1)

        await asyncio.wait_for(relay.stop(), timeout=1.0)

    async def test_no_audio_is_sent_before_server_ready(self):
        wl = FakeWhisperLive(auto_ready=False)
        h = Harness([wl])
        relay = h.relay()
        starting = asyncio.create_task(relay.start())
        await _until(lambda: len(wl.sent) == 1)
        relay.feed(b"\x00" * 4)
        await asyncio.sleep(0.02)
        assert wl.audio == []
        assert not starting.done()

        wl.push(message="SERVER_READY")
        await starting
        await _until(lambda: len(wl.audio) == 1)
        await relay.stop()

    async def test_start_fails_fast_when_whisperlive_is_unreachable(self):
        h = Harness([])
        with pytest.raises(InRoomRelayError, match="Could not reach"):
            await h.relay().start()
        assert len(h.connect_kwargs) == 1

    async def test_start_reports_a_full_server(self):
        wl = FakeWhisperLive(auto_ready=False)
        h = Harness([wl])
        relay = h.relay()
        starting = asyncio.create_task(relay.start())
        await _until(lambda: len(wl.sent) == 1)
        wl.push(status="WAIT", message=3.5)

        with pytest.raises(InRoomRelayError, match="busy"):
            await starting

    async def test_reconnects_after_disconnect_and_keeps_transcribing(self):
        first, second = FakeWhisperLive(), FakeWhisperLive()
        h = Harness([first, second])
        relay = h.relay()
        await relay.start()
        relay.feed(b"\x00" * 4)
        await _until(lambda: len(first.audio) == 1)
        first.push(segments=[_seg(0, 2, "before the drop")])
        await _until(lambda: len(h.frames) == 1)

        # WhisperLive's --max_connection_time ran out.
        first.push(message="DISCONNECT")
        await _until(lambda: len(h.opened) == 2)
        relay.feed(b"\x02" * 4)
        await _until(lambda: len(second.audio) == 1)
        second.push(segments=[_seg(0, 1, "after.", completed=True)])
        await _until(lambda: len(h.frames) == 3)

        # The draft from the first connection was kept, not lost.
        assert [s["text"] for s in h.frames[1][0]] == ["before the drop"]
        assert [s["text"] for s in h.frames[2][0]] == ["after."]
        assert second.options["uid"] != first.options["uid"]
        assert {"type": "transcriber", "status": "reconnecting"} in h.statuses
        assert {"type": "transcriber", "status": "ready"} in h.statuses
        assert first.closed is True
        await relay.stop()

    async def test_gives_up_with_an_error_when_reconnects_keep_failing(self):
        first = FakeWhisperLive()
        h = Harness([first])
        relay = h.relay()
        await relay.start()

        first.drop()

        await _until(lambda: any(s["type"] == "error" for s in h.statuses))
        # The original connection plus one attempt per configured delay.
        assert len(h.connect_kwargs) == 3
        await relay.stop()

    async def test_oldest_audio_is_dropped_when_the_transcriber_falls_behind(
        self, monkeypatch
    ):
        monkeypatch.setattr(relay_module, "MAX_QUEUED_CHUNKS", 2)
        wl = FakeWhisperLive(auto_ready=False)
        h = Harness([wl])
        relay = h.relay()
        starting = asyncio.create_task(relay.start())
        await _until(lambda: len(wl.sent) == 1)

        for i in range(4):
            relay.feed(bytes([i]) * 4)
        assert relay.dropped_chunks == 2

        wl.push(message="SERVER_READY")
        await starting
        await _until(lambda: len(wl.audio) == 2)
        assert wl.audio == [bytes([2]) * 4, bytes([3]) * 4]
        await relay.stop()

    async def test_api_key_is_sent_as_a_bearer_header(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = InRoomRelay(
            session_id="s1",
            on_transcript=h.on_transcript,
            on_status=h.on_status,
            config=WhisperLiveConfig(url="ws://wl:9090", model="base", api_key="k"),
            connect=h.connect,
        )
        await relay.start()
        assert h.connect_kwargs[0]["extra_headers"] == {"Authorization": "Bearer k"}
        assert wl.options["model"] == "base"
        assert wl.options["language"] is None
        await relay.stop()

    async def test_speaker_detection_is_requested_and_labels_segments(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay(speaker_detection=True)

        await relay.start()
        assert wl.options["enable_diarization"] is True
        assert "diarization_threshold" not in wl.options

        relay.feed(b"\x00" * 6400)
        await _until(lambda: len(wl.audio) == 1)
        wl.push(
            segments=[
                _seg(0, 2, "Looks good.", completed=True, speaker="SPEAKER_00"),
                _seg(2, 4, "Agreed.", completed=True, speaker="SPEAKER_01"),
            ]
        )
        await _until(lambda: len(h.frames) == 1)
        assert [s["speaker"] for s in h.frames[0][0]] == ["Speaker 1", "Speaker 2"]
        await relay.stop()

    async def test_speaker_numbers_are_not_reused_after_a_reconnect(self):
        first, second = FakeWhisperLive(), FakeWhisperLive()
        h = Harness([first, second])
        relay = h.relay(speaker_detection=True)

        await relay.start()
        relay.feed(b"\x00" * 6400)
        await _until(lambda: len(first.audio) == 1)
        first.push(segments=[_seg(0, 2, "One.", completed=True, speaker="SPEAKER_00")])
        await _until(lambda: len(h.frames) == 1)
        first.push(message="DISCONNECT")

        await _until(lambda: len(h.opened) == 2)
        relay.feed(b"\x01" * 6400)
        await _until(lambda: len(second.audio) == 1)
        second.push(segments=[_seg(0, 2, "Two.", completed=True, speaker="SPEAKER_00")])
        await _until(lambda: len(h.frames) == 2)
        assert h.frames[0][0][0]["speaker"] == "Speaker 1"
        assert h.frames[1][0][0]["speaker"] == "Speaker 2"
        await relay.stop()

    async def test_hotwords_are_sent_on_every_connection(self):
        first, second = FakeWhisperLive(), FakeWhisperLive()
        h = Harness([first, second])
        relay = h.relay(hotwords="mk020, roto")

        await relay.start()
        assert first.options["hotwords"] == "mk020, roto"
        first.push(message="DISCONNECT")
        await _until(lambda: len(h.opened) == 2 and second.sent)
        assert second.options["hotwords"] == "mk020, roto"
        await relay.stop()

    def test_speaker_settings_come_from_the_environment(self, monkeypatch):
        monkeypatch.delenv("DNA_IN_ROOM_SPEAKER_DETECTION", raising=False)
        monkeypatch.delenv("DNA_IN_ROOM_SPEAKER_THRESHOLD", raising=False)
        config = WhisperLiveConfig()
        assert (config.speaker_detection, config.speaker_threshold) == (True, None)

        monkeypatch.setenv("DNA_IN_ROOM_SPEAKER_DETECTION", "false")
        monkeypatch.setenv("DNA_IN_ROOM_SPEAKER_THRESHOLD", "0.4")
        config = WhisperLiveConfig()
        assert (config.speaker_detection, config.speaker_threshold) == (False, 0.4)

        monkeypatch.setenv("DNA_IN_ROOM_SPEAKER_THRESHOLD", "loose")
        assert WhisperLiveConfig().speaker_threshold is None

    async def test_speaker_threshold_is_passed_when_set(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = InRoomRelay(
            session_id="s1",
            on_transcript=h.on_transcript,
            on_status=h.on_status,
            config=WhisperLiveConfig(
                url="ws://wl:9090",
                model="small",
                api_key=None,
                speaker_detection=True,
                speaker_threshold=0.4,
            ),
            connect=h.connect,
        )
        await relay.start()
        assert wl.options["diarization_threshold"] == 0.4
        await relay.stop()

    async def test_speaker_count_caps_the_speakers_whisperlive_may_create(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay(speaker_detection=True, max_speakers=2)
        await relay.start()
        assert wl.options["max_speakers"] == 2
        await relay.stop()

    async def test_speaker_count_is_not_sent_without_detection(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = h.relay(max_speakers=2)
        await relay.start()
        assert "max_speakers" not in wl.options
        await relay.stop()


class FakeEmbedder:
    """Embeds a chunk as a fixed voice chosen by the chunk's first byte."""

    def __init__(self, voices, available=True):
        self.voices = voices
        self.is_available = available
        self.requests: list[bytes] = []
        self.closed = False

    async def available(self):
        return self.is_available

    async def embed(self, pcm):
        self.requests.append(pcm)
        return self.voices.get(pcm[:1])

    async def close(self):
        self.closed = True


def _audio(marker: bytes, seconds: float) -> bytes:
    return marker * int(seconds * 16000 * 4)


class TestInRoomRelayOwnSpeakerDetection:
    VOICES = {b"\x01": [1.0, 0.0, 0.0], b"\x02": [0.0, 1.0, 0.0]}

    def _relay(self, h, embedder, **kwargs):
        self.relabels: list[list[dict]] = []

        async def on_relabel(segments):
            self.relabels.append(segments)

        return h.relay(
            speaker_detection=True, embedder=embedder, on_relabel=on_relabel, **kwargs
        )

    async def test_segments_are_labelled_from_their_own_audio(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        embedder = FakeEmbedder(self.VOICES)
        relay = self._relay(h, embedder)

        await relay.start()
        # DNA decides, so WhisperLive is not asked to.
        assert "enable_diarization" not in wl.options

        relay.feed(_audio(b"\x01", 3))
        relay.feed(_audio(b"\x02", 3))
        await _until(lambda: len(wl.audio) == 2)
        wl.push(
            segments=[
                _seg(0, 3, "Lighting works.", completed=True),
                _seg(3, 6, "Rim is hot.", completed=True),
            ]
        )
        await _until(lambda: len(h.frames) == 1)
        assert [s["speaker"] for s in h.frames[0][0]] == ["Speaker 1", "Speaker 2"]
        # Each request was exactly that segment's three seconds of audio.
        assert embedder.requests == [_audio(b"\x01", 3), _audio(b"\x02", 3)]

        await relay.stop()
        assert embedder.closed is True

    async def test_a_reworded_segment_is_not_embedded_again(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        embedder = FakeEmbedder(self.VOICES)
        relay = self._relay(h, embedder)
        await relay.start()
        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(wl.audio) == 1)

        wl.push(segments=[_seg(0, 3, "Looks god.", completed=True)])
        await _until(lambda: len(h.frames) == 1)
        wl.push(segments=[_seg(0, 3, "Looks good.", completed=True)])
        await _until(lambda: len(h.frames) == 2)

        assert h.frames[1][0][0]["speaker"] == "Speaker 1"
        assert len(embedder.requests) == 1
        await relay.stop()

    async def test_text_cut_off_by_stop_is_labelled_too(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = self._relay(h, FakeEmbedder(self.VOICES))
        await relay.start()
        relay.feed(_audio(b"\x01", 3))
        relay.feed(_audio(b"\x02", 3))
        await _until(lambda: len(wl.audio) == 2)
        wl.push(
            segments=[
                _seg(0, 3, "First.", completed=True),
                _seg(3, 6, "and good luck with that"),
            ]
        )
        await _until(lambda: len(h.frames) == 1)

        await relay.stop()
        final = h.frames[-1][0]
        assert [(s["text"], s["speaker"]) for s in final] == [
            ("and good luck with that", "Speaker 2")
        ]

    async def test_corrected_labels_are_sent_to_on_relabel(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = self._relay(h, FakeEmbedder(self.VOICES))
        await relay.start()
        # One second: too short to found a speaker, so it waits unlabelled.
        relay.feed(_audio(b"\x01", 1))
        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(wl.audio) == 2)
        wl.push(segments=[_seg(0, 1, "Okay.", completed=True)])
        await _until(lambda: len(h.frames) == 1)
        assert h.frames[0][0][0]["speaker"] == "Speaker"

        wl.push(segments=[_seg(1, 4, "Let's look at the shot.", completed=True)])
        await _until(lambda: len(h.frames) == 2)
        await relay.stop()

        corrected = [s for batch in self.relabels for s in batch]
        assert [(s["text"], s["speaker"]) for s in corrected] == [
            ("Okay.", "Speaker 1")
        ]
        # The correction is the same segment, not a new one.
        assert corrected[0]["segment_id"] == h.frames[0][0][0]["segment_id"]

    async def test_speakers_are_remembered_across_a_reconnect(self):
        first, second = FakeWhisperLive(), FakeWhisperLive()
        h = Harness([first, second])
        relay = self._relay(h, FakeEmbedder(self.VOICES))
        await relay.start()
        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(first.audio) == 1)
        first.push(segments=[_seg(0, 3, "One.", completed=True)])
        await _until(lambda: len(h.frames) == 1)
        first.push(message="DISCONNECT")

        await _until(lambda: len(h.opened) == 2)
        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(second.audio) == 1)
        second.push(segments=[_seg(0, 3, "Two.", completed=True)])
        await _until(lambda: len(h.frames) == 2)

        # Same voice, same number: DNA kept the voices, unlike WhisperLive.
        assert h.frames[1][0][0]["speaker"] == "Speaker 1"
        await relay.stop()

    async def test_falls_back_to_whisperlive_labels_without_the_service(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        embedder = FakeEmbedder(self.VOICES, available=False)
        relay = self._relay(h, embedder)
        await relay.start()
        assert wl.options["enable_diarization"] is True

        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(wl.audio) == 1)
        wl.push(segments=[_seg(0, 3, "One.", completed=True, speaker="SPEAKER_00")])
        await _until(lambda: len(h.frames) == 1)
        assert h.frames[0][0][0]["speaker"] == "Speaker 1"
        assert embedder.requests == []
        await relay.stop()

    async def test_a_failed_embedding_does_not_hold_up_the_transcript(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = self._relay(h, FakeEmbedder({}))  # every embed returns None
        await relay.start()
        relay.feed(_audio(b"\x01", 3))
        await _until(lambda: len(wl.audio) == 1)
        wl.push(segments=[_seg(0, 3, "One.", completed=True)])
        await _until(lambda: len(h.frames) == 1)
        assert h.frames[0][0][0]["speaker"] == "Speaker"
        await relay.stop()

    async def test_the_speaker_count_reaches_the_tracker(self):
        wl = FakeWhisperLive()
        h = Harness([wl])
        relay = self._relay(h, FakeEmbedder(self.VOICES), max_speakers=1)
        await relay.start()
        assert "max_speakers" not in wl.options
        relay.feed(_audio(b"\x01", 3))
        relay.feed(_audio(b"\x02", 3))
        await _until(lambda: len(wl.audio) == 2)
        wl.push(
            segments=[
                _seg(0, 3, "One.", completed=True),
                _seg(3, 6, "Two.", completed=True),
            ]
        )
        await _until(lambda: len(h.frames) == 1)
        assert [s["speaker"] for s in h.frames[0][0]] == ["Speaker 1", "Speaker 1"]
        await relay.stop()
