"""Tests for WS /ws/sessions/{id}/audio (in-room microphone ingest)."""

import asyncio
import os
from contextlib import contextmanager
from unittest import mock

import main
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from main import app

from dna import audio_recordings
from dna.events import get_event_publisher, reset_event_publisher
from dna.models.session import Session
from dna.transcription_providers.whisperlive import InRoomRelayError
from dna.transcription_providers.whisperlive import provider as whisperlive_provider
from dna.transcription_service import (
    get_transcription_service,
    reset_transcription_service,
)

SESSION_ID = "507f1f77bcf86cd799439011"
URL = f"/ws/sessions/{SESSION_ID}/audio?token=test@example.com"
CHUNK = b"\x00" * 6400  # 100 ms of 16 kHz float32


def _session(**overrides) -> Session:
    data = {
        "_id": SESSION_ID,
        "project_id": "124",
        "playlist_ids": ["42"],
        "in_review_playlist_id": "42",
        "in_review_version_id": "7",
        "transcription_paused": False,
    }
    data.update(overrides)
    return Session(**data)


class FakeRelay:
    """Records what the endpoint does with the relay; no WhisperLive needed."""

    instances: list["FakeRelay"] = []
    start_error: Exception | None = None
    # A (confirmed, pending) frame to emit as soon as the relay starts.
    emit_on_start: tuple[list, list] | None = None
    # Corrected segments to send through on_relabel after that frame, and
    # something to run in between (the review moving on, say).
    relabel_on_start: list | None = None
    before_relabel = None

    def __init__(
        self,
        session_id,
        on_transcript,
        on_status,
        language=None,
        hotwords=None,
        max_speakers=None,
        embedder=None,
        on_relabel=None,
    ):
        self.embedder = embedder
        self.on_relabel = on_relabel
        self.hotwords = hotwords
        self.max_speakers = max_speakers
        self.session_id = session_id
        self.on_transcript = on_transcript
        self.on_status = on_status
        self.language = language
        self.chunks: list[bytes] = []
        self.started = False
        self.stopped = False
        FakeRelay.instances.append(self)

    async def start(self):
        if FakeRelay.start_error is not None:
            raise FakeRelay.start_error
        self.started = True
        if FakeRelay.emit_on_start is not None:
            await self.on_transcript(*FakeRelay.emit_on_start)
        if FakeRelay.relabel_on_start is not None:
            if FakeRelay.before_relabel is not None:
                FakeRelay.before_relabel()
            await self.on_relabel(FakeRelay.relabel_on_start)

    def feed(self, chunk):
        self.chunks.append(chunk)

    async def stop(self):
        self.stopped = True


@contextmanager
def _in_room(enabled=True):
    env = {"DNA_ENABLE_IN_ROOM_TRANSCRIPTION": "true" if enabled else "false"}
    with mock.patch.dict(os.environ, env, clear=False):
        yield


class TestInRoomAudioWebSocket:
    def setup_method(self):
        reset_event_publisher()
        reset_transcription_service()
        FakeRelay.instances = []
        FakeRelay.start_error = None
        FakeRelay.emit_on_start = None
        FakeRelay.relabel_on_start = None
        FakeRelay.before_relabel = None
        self.storage = mock.AsyncMock()
        self.storage.get_session.return_value = _session()
        self.storage.upsert_segment = mock.AsyncMock()
        self.storage.get_project_glossary.return_value = None
        svc = get_transcription_service()
        svc.event_publisher = get_event_publisher()
        svc.storage_provider = self.storage
        self.recordings = svc.recordings
        self.patches = [
            mock.patch.object(whisperlive_provider, "InRoomRelay", FakeRelay),
            mock.patch.object(
                main, "get_storage_provider_cached", lambda: self.storage
            ),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(app)

    def teardown_method(self):
        for p in self.patches:
            p.stop()
        reset_event_publisher()
        reset_transcription_service()

    def _connect(self, url=URL):
        return self.client.websocket_connect(url)

    def test_rejected_when_in_room_is_disabled(self):
        with _in_room(enabled=False):
            with pytest.raises(WebSocketDisconnect) as exc:
                with self._connect():
                    pass
        assert exc.value.code == 1008
        assert FakeRelay.instances == []

    def test_rejected_without_a_valid_token(self):
        with (
            _in_room(),
            mock.patch.object(main, "_authenticate_ws_token", return_value=None),
        ):
            with pytest.raises(WebSocketDisconnect) as exc:
                with self._connect():
                    pass
        assert exc.value.code == 1008

    def test_rejected_for_an_unknown_session(self):
        self.storage.get_session.return_value = None
        with _in_room():
            with pytest.raises(WebSocketDisconnect) as exc:
                with self._connect():
                    pass
        assert exc.value.code == 1008

    def test_first_message_must_be_start(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "hello"})
            assert ws.receive_json()["type"] == "error"
        assert FakeRelay.instances == []

    def test_rejects_other_sample_rates(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start", "sample_rate": 48000})
            assert "16 kHz" in ws.receive_json()["error"]
        assert FakeRelay.instances == []

    def test_start_streams_audio_and_marks_the_session_in_room(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start", "language": "fr"})
            assert ws.receive_json()["type"] == "ready"
            relay = FakeRelay.instances[0]
            assert relay.started and relay.language == "fr"

            ws.send_bytes(CHUNK)
            ws.send_bytes(b"\x00" * 6401)  # torn float32 frame: ignored
            ws.send_bytes(b"")
            ws.send_bytes(CHUNK)
            ws.send_json({"type": "ping", "ts": 5})
            assert ws.receive_json() == {"type": "pong", "ts": 5}
            ws.send_json({"type": "stop"})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()

        assert relay.chunks == [CHUNK, CHUNK]
        assert relay.stopped is True
        assert self.recordings.recordings == {}
        self.storage.update_session.assert_awaited_once_with(
            SESSION_ID,
            {
                "meeting_mode": "in_room",
                "transcription_paused": False,
                "transcription_resumed_at": None,
            },
        )

    def test_glossary_terms_are_given_to_the_transcriber(self):
        self.storage.get_project_glossary.return_value = mock.Mock(
            content="mk020 - the market sequence"
        )
        with (
            mock.patch.object(
                audio_recordings,
                "get_default_glossary_global",
                return_value="comp: compositing",
            ),
            _in_room(),
            self._connect() as ws,
        ):
            ws.send_json({"type": "start"})
            assert ws.receive_json()["type"] == "ready"
        self.storage.get_project_glossary.assert_awaited_once_with("124")
        assert FakeRelay.instances[0].hotwords == "mk020, comp"

    def test_a_glossary_failure_does_not_stop_the_recording(self):
        self.storage.get_project_glossary.side_effect = RuntimeError("db down")
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            assert ws.receive_json()["type"] == "ready"
        assert FakeRelay.instances[0].hotwords is None

    def test_speaker_count_is_passed_to_the_transcriber(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start", "max_speakers": 2})
            assert ws.receive_json()["type"] == "ready"
        assert FakeRelay.instances[0].max_speakers == 2

    def test_missing_or_implausible_speaker_count_means_not_sure(self):
        for value in (None, 0, 11, "2", True, 2.5):
            with _in_room(), self._connect() as ws:
                ws.send_json({"type": "start", "max_speakers": value})
                ws.receive_json()
            assert FakeRelay.instances[-1].max_speakers is None

    def test_blank_or_malformed_language_means_auto_detect(self):
        for language in ("", "English", 7):
            with _in_room(), self._connect() as ws:
                ws.send_json({"type": "start", "language": language})
                ws.receive_json()
            assert FakeRelay.instances[-1].language is None

    def test_relay_is_stopped_when_the_client_just_disconnects(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            ws.receive_json()
        assert FakeRelay.instances[0].stopped is True

    def test_start_failure_is_reported_and_leaves_the_session_untouched(self):
        FakeRelay.start_error = InRoomRelayError(
            "Could not reach the transcription server."
        )
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            assert ws.receive_json() == {
                "type": "error",
                "error": "Could not reach the transcription server.",
            }
        self.storage.update_session.assert_not_awaited()
        assert self.recordings.recordings == {}

    def test_transcripts_are_stored_and_broadcast_for_the_in_review_version(self):
        publisher = get_event_publisher()
        publisher.ws_manager.broadcast = mock.AsyncMock()
        segment = {
            "segment_id": "dna-s:0",
            "text": "Looks good.",
            "speaker": "Speaker",
            "start_time": 0.0,
            "end_time": 2.0,
            "absolute_start_time": "2026-12-05T17:00:00Z",
            "absolute_end_time": "2026-12-05T17:00:02Z",
            "completed": True,
        }
        FakeRelay.emit_on_start = ([segment], [])
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            ws.receive_json()

        self.storage.upsert_segment.assert_awaited_once()
        kwargs = self.storage.upsert_segment.await_args.kwargs
        assert kwargs["playlist_id"] == "42"
        assert kwargs["version_id"] == "7"
        assert kwargs["segment_id"] == "dna-s:0"
        envelope = publisher.ws_manager.broadcast.await_args.args[0]
        assert envelope["type"] == "transcript"
        assert envelope["session_id"] == SESSION_ID
        assert envelope["speaker"] == "Speaker"

    def test_a_corrected_speaker_goes_back_to_the_version_it_was_stored_under(self):
        publisher = get_event_publisher()
        publisher.ws_manager.broadcast = mock.AsyncMock()
        segment = {
            "segment_id": "dna-s:0",
            "text": "Looks good.",
            "speaker": "Speaker 2",
            "start_time": 0.0,
            "end_time": 2.0,
            "absolute_start_time": "2026-12-05T17:00:00Z",
            "absolute_end_time": "2026-12-05T17:00:02Z",
            "completed": True,
        }
        FakeRelay.emit_on_start = ([segment], [])
        FakeRelay.relabel_on_start = [
            {**segment, "speaker": "Speaker 1"},
            # Never stored (arrived while paused, say): nothing to correct.
            {**segment, "segment_id": "dna-s:unknown"},
        ]

        def review_moves_on():
            self.storage.get_session.return_value = _session(
                in_review_version_id="8", transcription_paused=True
            )

        FakeRelay.before_relabel = review_moves_on
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            ws.receive_json()

        assert self.storage.upsert_segment.await_count == 2
        correction = self.storage.upsert_segment.await_args_list[1].kwargs
        assert (correction["playlist_id"], correction["version_id"]) == ("42", "7")
        assert correction["segment_id"] == "dna-s:0"
        assert correction["data"].speaker == "Speaker 1"
        envelope = publisher.ws_manager.broadcast.await_args.args[0]
        assert envelope["version_id"] == "7"
        # No frame speaker, so clients leave the text in progress alone.
        assert envelope["speaker"] is None

    def test_an_embedder_is_given_to_the_relay_when_speakers_are_detected(self):
        with _in_room(), self._connect() as ws:
            ws.send_json({"type": "start"})
            ws.receive_json()
        assert FakeRelay.instances[0].embedder.url == "http://speaker-embedding:9100"

        for env in (
            {"DNA_IN_ROOM_SPEAKER_DETECTION": "false"},
            {"SPEAKER_EMBEDDING_URL": "off"},
        ):
            with mock.patch.dict(os.environ, env), _in_room(), self._connect() as ws:
                ws.send_json({"type": "start"})
                ws.receive_json()
            assert FakeRelay.instances[-1].embedder is None

    def test_a_second_recording_takes_over_the_session(self):
        with _in_room(), self._connect() as first:
            first.send_json({"type": "start"})
            first.receive_json()
            with self._connect() as second:
                second.send_json({"type": "start"})
                assert second.receive_json()["type"] == "ready"
                assert first.receive_json() == {
                    "type": "stopped",
                    "reason": "superseded",
                }
                assert len(self.recordings.recordings) == 1
        assert [r.stopped for r in FakeRelay.instances] == [True, True]
        assert self.recordings.recordings == {}


class TestInRoomReconnect(TestInRoomAudioWebSocket):
    """A browser that loses its connection carries on with the same recording."""

    def _start(self, ws, **extra):
        ws.send_json({"type": "start", **extra})
        return ws.receive_json()

    def test_a_dropped_connection_holds_the_recording_for_the_browser(self):
        with _in_room():
            with self._connect() as first:
                ready = self._start(first)
                first.send_bytes(CHUNK)
                first.close(code=1006)
            relay = FakeRelay.instances[0]
            assert relay.stopped is False
            assert SESSION_ID in self.recordings.recordings

            with self._connect() as second:
                again = self._start(second, resume=ready["recording_id"])
                assert again == {
                    "type": "ready",
                    "recording_id": ready["recording_id"],
                    "resumed": True,
                }
                second.send_bytes(CHUNK)
                second.send_json({"type": "stop"})
                with pytest.raises(WebSocketDisconnect):
                    second.receive_json()

        # Same relay throughout, so the voices it learned are kept.
        assert len(FakeRelay.instances) == 1
        assert relay.chunks == [CHUNK, CHUNK]
        assert relay.stopped is True
        assert self.recordings.recordings == {}
        self.storage.update_session.assert_awaited_once()

    def test_a_recording_nobody_returns_to_is_ended(self):
        with _in_room(), mock.patch.object(audio_recordings, "RESUME_GRACE_SECONDS", 0):
            with self._connect() as ws:
                self._start(ws)
                ws.close(code=1006)
        assert FakeRelay.instances[0].stopped is True
        assert self.recordings.recordings == {}

    def test_an_unknown_recording_id_starts_a_new_recording(self):
        with _in_room(), self._connect() as ws:
            ready = self._start(ws, resume="gone")
            assert "resumed" not in ready
            assert ready["recording_id"] != "gone"
        assert len(FakeRelay.instances) == 1

    def test_another_window_takes_over_a_held_recording(self):
        with _in_room():
            with self._connect() as first:
                self._start(first)
                first.close(code=1006)
            with self._connect() as second:
                assert "resumed" not in self._start(second)
        assert len(FakeRelay.instances) == 2
        assert [r.stopped for r in FakeRelay.instances] == [True, True]
        assert self.recordings.recordings == {}

    def test_a_transcriber_failure_while_detached_ends_the_recording(self):
        with _in_room():
            with self._connect() as first:
                ready = self._start(first)
                first.close(code=1006)
            relay = FakeRelay.instances[0]

            async def fail():
                await relay.on_status({"type": "error", "error": "x"})
                await asyncio.gather(*self.recordings.tasks)

            asyncio.run(fail())
            assert relay.stopped is True
            assert self.recordings.recordings == {}
            with self._connect() as second:
                again = self._start(second, resume=ready["recording_id"])
                assert "resumed" not in again
        assert relay.stopped is True
        assert len(FakeRelay.instances) == 2
