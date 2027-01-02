"""Tests for starting and stopping a recording from DNA through a recorder."""

import asyncio
import threading
from unittest import mock

import main
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from main import app, get_storage_provider_cached

from dna.events import EventType, get_event_publisher, reset_event_publisher
from dna.models.session import Session
from dna.recording.remote import (
    NoRecorderError,
    RecorderRefusedError,
    RecorderRegistry,
    RecorderTimeoutError,
    get_recorder_registry,
    reset_recorder_registry,
    status_of,
)

SESSION_ID = "507f1f77bcf86cd799439011"
WS_URL = f"/ws/sessions/{SESSION_ID}/recorder?token=driver@example.com&source=rv"


class FakeSocket:
    """A recorder's socket; ``answer`` decides what it replies to a request."""

    def __init__(self, registry=None, answer=None, broken=False):
        self.registry = registry
        self.answer = answer
        self.broken = broken
        self.sent: list[dict] = []
        self.closed = False
        self.recorder = None

    async def send_json(self, data):
        if self.broken:
            raise RuntimeError("socket is closed")
        self.sent.append(data)
        if self.answer is not None and data.get("type") in ("start", "stop"):
            reply = {"type": "result", "request_id": data["request_id"], **self.answer}
            self.registry.resolve(self.recorder, reply)

    async def close(self, code=1000, reason=None):
        self.closed = True


@pytest.fixture
def events():
    reset_event_publisher()
    seen = []

    async def record(event_type, payload):
        seen.append((event_type, payload))

    get_event_publisher().subscribe_all(record)
    yield seen
    reset_event_publisher()


async def _connect(registry, **socket_args):
    socket = FakeSocket(registry, **socket_args)
    socket.recorder = await registry.connect(
        SESSION_ID, socket, "driver@example.com", "rv"
    )
    return socket


class TestRegistry:
    async def test_no_recorder(self, events):
        registry = RecorderRegistry()
        assert status_of(registry.get(SESSION_ID)).connected is False
        with pytest.raises(NoRecorderError):
            await registry.request(SESSION_ID, "start", "ada@example.com")

    async def test_connecting_and_leaving_are_announced(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry)
        status = status_of(registry.get(SESSION_ID))
        assert (status.connected, status.user, status.source) == (
            True,
            "driver@example.com",
            "rv",
        )
        await registry.disconnect(socket.recorder)
        assert registry.get(SESSION_ID) is None
        assert [(t, p["session_id"], p["connected"]) for t, p in events] == [
            (EventType.RECORDING_RECORDER_CHANGED, SESSION_ID, True),
            (EventType.RECORDING_RECORDER_CHANGED, SESSION_ID, False),
        ]
        assert events[0][1]["user"] == "driver@example.com"

    async def test_a_request_reaches_the_recorder_with_who_asked(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry, answer={"ok": True})
        await registry.request(SESSION_ID, "start", "ada@example.com")
        sent = socket.sent[0]
        assert (sent["type"], sent["requested_by"]) == ("start", "ada@example.com")
        assert sent["request_id"]
        assert socket.recorder.pending == {}

    async def test_a_refusal_carries_the_recorders_reason(self, events):
        registry = RecorderRegistry()
        await _connect(registry, answer={"ok": False, "error": " No microphone. "})
        with pytest.raises(RecorderRefusedError, match="^No microphone.$"):
            await registry.request(SESSION_ID, "start", "ada@example.com")

    async def test_a_refusal_without_a_reason_still_says_something(self, events):
        registry = RecorderRegistry()
        await _connect(registry, answer={"ok": False, "error": 7})
        with pytest.raises(RecorderRefusedError, match="could not do that"):
            await registry.request(SESSION_ID, "stop", "ada@example.com")

    async def test_no_answer_times_out(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry)
        with pytest.raises(RecorderTimeoutError):
            await registry.request(SESSION_ID, "start", "ada@example.com", timeout=0.01)
        assert socket.recorder.pending == {}

    async def test_a_recorder_that_has_gone_counts_as_none(self, events):
        registry = RecorderRegistry()
        await _connect(registry, broken=True)
        with pytest.raises(NoRecorderError):
            await registry.request(SESSION_ID, "start", "ada@example.com")

    async def test_unknown_actions_are_refused(self, events):
        registry = RecorderRegistry()
        await _connect(registry, answer={"ok": True})
        with pytest.raises(ValueError):
            await registry.request(SESSION_ID, "delete", "ada@example.com")

    async def test_the_latest_connection_replaces_the_earlier_one(self, events):
        registry = RecorderRegistry()
        first = await _connect(registry)
        second = await _connect(registry, answer={"ok": True})
        assert first.sent == [{"type": "replaced"}]
        assert first.closed
        assert registry.get(SESSION_ID) is second.recorder
        # The first one's socket closing must not remove the second.
        await registry.disconnect(first.recorder)
        assert registry.get(SESSION_ID) is second.recorder
        await registry.request(SESSION_ID, "start", "ada@example.com")
        assert [p["connected"] for _, p in events] == [True, True]

    async def test_a_request_waiting_on_a_recorder_that_leaves_is_refused(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry)
        waiting = asyncio.create_task(
            registry.request(SESSION_ID, "start", "ada@example.com")
        )
        await asyncio.sleep(0)
        await registry.disconnect(socket.recorder)
        with pytest.raises(RecorderRefusedError, match="disconnected"):
            await waiting

    async def test_pause_stops_and_resume_starts_a_new_recording(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry, answer={"ok": True})
        await registry.pause(SESSION_ID, "ada@example.com")
        assert status_of(registry.get(SESSION_ID)).paused is True
        await registry.resume(SESSION_ID, "ada@example.com")
        assert status_of(registry.get(SESSION_ID)).paused is False
        assert [(m["type"], m.get("reason")) for m in socket.sent] == [
            ("stop", "pause"),
            ("start", "resume"),
        ]
        assert [p["paused"] for _, p in events] == [False, True, False]

    async def test_a_pause_that_is_refused_does_not_pause(self, events):
        registry = RecorderRegistry()
        await _connect(registry, answer={"ok": False, "error": "RV is not recording."})
        with pytest.raises(RecorderRefusedError):
            await registry.pause(SESSION_ID, "ada@example.com")
        assert status_of(registry.get(SESSION_ID)).paused is False

    async def test_stop_while_paused_ends_the_pause_without_asking(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry, answer={"ok": True})
        await registry.pause(SESSION_ID, "ada@example.com")
        await registry.stop(SESSION_ID, "ada@example.com")
        assert status_of(registry.get(SESSION_ID)).paused is False
        assert [m["type"] for m in socket.sent] == ["stop"]
        # Not paused: a stop is passed on, and a start clears nothing.
        await registry.stop(SESSION_ID, "ada@example.com")
        await registry.start(SESSION_ID, "ada@example.com")
        assert [m["type"] for m in socket.sent] == ["stop", "stop", "start"]

    async def test_status_from_the_recorder_is_cleaned_and_announced_once(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry)
        report = {
            "phase": "uploading",
            "progress": 140,
            "microphone": "  Recording and transcribing ",
        }
        await registry.update_status(socket.recorder, report)
        await registry.update_status(socket.recorder, report)
        status = status_of(registry.get(SESSION_ID))
        assert (status.phase, status.progress, status.microphone) == (
            "uploading",
            100,
            "Recording and transcribing",
        )
        assert len(events) == 2  # connected, then one change

        await registry.update_status(
            socket.recorder, {"phase": "dancing", "progress": True, "microphone": 3}
        )
        status = status_of(registry.get(SESSION_ID))
        assert (status.phase, status.progress, status.microphone) == (None, None, None)

    async def test_recording_started_at_the_recorder_ends_a_pause(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry, answer={"ok": True})
        await registry.pause(SESSION_ID, "ada@example.com")
        await registry.update_status(socket.recorder, {"phase": "saving"})
        assert status_of(registry.get(SESSION_ID)).paused is True
        await registry.update_status(socket.recorder, {"phase": "recording"})
        assert status_of(registry.get(SESSION_ID)).paused is False

    async def test_status_from_a_replaced_recorder_is_not_announced(self, events):
        registry = RecorderRegistry()
        first = await _connect(registry)
        await _connect(registry)
        seen = len(events)
        await registry.update_status(first.recorder, {"phase": "recording"})
        assert len(events) == seen

    async def test_stray_and_repeated_answers_are_ignored(self, events):
        registry = RecorderRegistry()
        socket = await _connect(registry, answer={"ok": True})
        registry.resolve(socket.recorder, {"request_id": "nope", "ok": True})
        registry.resolve(socket.recorder, {"ok": True})
        await registry.request(SESSION_ID, "stop", "ada@example.com")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "true")
    reset_event_publisher()
    reset_recorder_registry()
    storage = mock.AsyncMock()
    storage.get_session.side_effect = lambda session_id: (
        Session(_id=SESSION_ID, project_id="124", playlist_ids=["45"])
        if session_id == SESSION_ID
        else None
    )
    app.dependency_overrides[get_storage_provider_cached] = lambda: storage
    monkeypatch.setattr(main, "get_storage_provider_cached", lambda: storage)
    # Entering the client gives the socket and the requests one event loop, as
    # in a running server. It also runs the app's startup, which must not
    # reach for a real database from a test.
    monkeypatch.setattr(app.router, "on_startup", [])
    monkeypatch.setattr(app.router, "on_shutdown", [])
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    reset_recorder_registry()
    reset_event_publisher()


def _post_in_background(client, path):
    result = {}

    def run():
        result["response"] = client.post(path)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, result


class TestApi:
    def test_routes_are_hidden_when_recording_is_off(self, api, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_AV_RECORDING", "false")
        assert api.get(f"/sessions/{SESSION_ID}/recorder").status_code == 404
        assert api.post(f"/sessions/{SESSION_ID}/recorder/start").status_code == 404
        with pytest.raises(WebSocketDisconnect) as closed:
            with api.websocket_connect(WS_URL):
                pass
        assert closed.value.code == 1008

    def test_unknown_session(self, api):
        other = "507f1f77bcf86cd799439099"
        assert api.get(f"/sessions/{other}/recorder").status_code == 404
        assert api.post(f"/sessions/{other}/recorder/stop").status_code == 404
        with pytest.raises(WebSocketDisconnect) as closed:
            with api.websocket_connect(f"/ws/sessions/{other}/recorder?token=a@b.c"):
                pass
        assert closed.value.code == 1008

    def test_socket_needs_a_valid_token(self, api, monkeypatch):
        monkeypatch.setattr(main, "_authenticate_ws_token", lambda token: None)
        with pytest.raises(WebSocketDisconnect) as closed:
            with api.websocket_connect(WS_URL):
                pass
        assert closed.value.code == 1008

    def test_without_a_recorder_start_is_refused(self, api):
        assert api.get(f"/sessions/{SESSION_ID}/recorder").json()["connected"] is False
        response = api.post(f"/sessions/{SESSION_ID}/recorder/start")
        assert response.status_code == 409
        assert "No recorder" in response.json()["detail"]

    def test_start_goes_to_the_recorder_and_its_answer_comes_back(self, api):
        with api.websocket_connect(WS_URL) as socket:
            assert socket.receive_json() == {"type": "ready"}
            status = api.get(f"/sessions/{SESSION_ID}/recorder").json()
            assert (status["connected"], status["source"]) == (True, "rv")
            assert status["user"]

            thread, result = _post_in_background(
                api, f"/sessions/{SESSION_ID}/recorder/start"
            )
            request = socket.receive_json()
            assert request["type"] == "start"
            assert request["requested_by"]
            socket.send_json(
                {"type": "result", "request_id": request["request_id"], "ok": True}
            )
            thread.join(10)
            assert result["response"].status_code == 200
            assert result["response"].json()["connected"] is True
        assert api.get(f"/sessions/{SESSION_ID}/recorder").json()["connected"] is False

    def test_a_refusal_is_a_409_with_the_reason(self, api):
        with api.websocket_connect(WS_URL) as socket:
            socket.receive_json()
            thread, result = _post_in_background(
                api, f"/sessions/{SESSION_ID}/recorder/stop"
            )
            request = socket.receive_json()
            assert request["type"] == "stop"
            socket.send_json(
                {
                    "type": "result",
                    "request_id": request["request_id"],
                    "ok": False,
                    "error": "RV is not recording.",
                }
            )
            thread.join(10)
        assert result["response"].status_code == 409
        assert result["response"].json()["detail"] == "RV is not recording."

    def test_no_answer_is_a_504(self, api, monkeypatch):
        monkeypatch.setattr("dna.recording.remote.START_TIMEOUT_SECONDS", 0.05)
        with api.websocket_connect(WS_URL) as socket:
            socket.receive_json()
            response = api.post(f"/sessions/{SESSION_ID}/recorder/start")
            assert response.status_code == 504

    def test_pause_and_resume_routes(self, api):
        with api.websocket_connect(WS_URL) as socket:
            socket.receive_json()
            for path, kind, reason, paused in (
                ("pause", "stop", "pause", True),
                ("resume", "start", "resume", False),
            ):
                thread, result = _post_in_background(
                    api, f"/sessions/{SESSION_ID}/recorder/{path}"
                )
                request = socket.receive_json()
                assert (request["type"], request["reason"]) == (kind, reason)
                socket.send_json(
                    {"type": "result", "request_id": request["request_id"], "ok": True}
                )
                thread.join(10)
                assert result["response"].status_code == 200
                assert result["response"].json()["paused"] is paused

    def test_the_recorders_status_is_served(self, api):
        with api.websocket_connect(WS_URL) as socket:
            socket.receive_json()
            socket.send_json({"type": "status", "phase": "uploading", "progress": 40})
            socket.send_json({"type": "ping", "ts": 1})
            socket.receive_json()  # the pong: the status before it was handled
            status = api.get(f"/sessions/{SESSION_ID}/recorder").json()
            assert (status["phase"], status["progress"]) == ("uploading", 40)

    def test_socket_ignores_noise_and_answers_pings(self, api):
        with api.websocket_connect(WS_URL) as socket:
            socket.receive_json()
            socket.send_text("not json")
            socket.send_json(["not", "an", "object"])
            socket.send_bytes(b"\x00")
            socket.send_json({"type": "ping", "ts": 5})
            assert socket.receive_json() == {"type": "pong", "ts": 5}

    def test_a_second_recorder_replaces_the_first(self, api):
        with api.websocket_connect(WS_URL) as first:
            first.receive_json()
            with api.websocket_connect(WS_URL) as second:
                assert second.receive_json() == {"type": "ready"}
                assert first.receive_json() == {"type": "replaced"}
                assert get_recorder_registry().get(SESSION_ID) is not None
