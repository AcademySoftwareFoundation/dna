"""Who may see and change what: WebSocket auth and event scoping, draft
ownership, ShotGrid access checks on playlist, project and meeting ids,
attachment paths, and same-user routes.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dna.models.draft_note import DraftNoteUpdate
from tests.auth_support import ARTIST, HEADERS


def _declared_access_checks(route):
    return {dependency.dependency.__name__ for dependency in route.dependencies}


def test_playlist_and_project_routes_declare_an_access_check(app):
    """A new route taking a playlist or project id must say who may use it.

    Without this, a forgotten check passes ``@with_auth`` and every other test.
    """
    import main

    expected = {
        "playlist_id": main.require_playlist_access.__name__,
        "project_id": main.require_project_access.__name__,
    }
    missing = sorted(
        f"{method} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute)
        for param, check in expected.items()
        if param in route.param_convertors
        and check not in _declared_access_checks(route)
        for method in route.methods
    )
    assert not missing, f"Routes without an access check: {missing}"


@pytest.fixture
def ws_auth(monkeypatch):
    import main

    monkeypatch.setenv("AUTH_PROVIDER", "shotgrid")
    check = mock.Mock(side_effect=lambda t: ARTIST if t == "good" else None)
    monkeypatch.setattr(main, "authenticate_ws_principal", check)
    return check


def _connection_count():
    from dna.events import get_event_publisher

    return get_event_publisher().ws_manager.connection_count


def _wait_for_connections(expected, timeout=2.0):

    deadline = time.monotonic() + timeout
    while _connection_count() < expected and time.monotonic() < deadline:
        time.sleep(0.01)
    return _connection_count()


def test_ws_registers_after_valid_token(client, ws_auth):
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": "good"}))
        assert _wait_for_connections(1) >= 1
    ws_auth.assert_called_once_with("good")


def _next_message(ws, timeout=5.0):
    """ws.receive() with a time limit, so a socket left open fails the test."""
    received = {}
    reader = threading.Thread(
        target=lambda: received.update(message=ws.receive()), daemon=True
    )
    reader.start()
    reader.join(timeout)
    if reader.is_alive():
        pytest.fail(f"no message within {timeout} s")
    return received["message"]


@pytest.mark.parametrize(
    "first_message",
    [
        json.dumps({"type": "auth", "token": "bad"}),
        json.dumps({"type": "auth", "token": None}),
        json.dumps({"type": "hello"}),
        "not json",
    ],
)
def test_ws_closes_without_valid_token(client, ws_auth, first_message):
    with client.websocket_connect("/ws") as ws:
        ws.send_text(first_message)
        message = _next_message(ws)
    assert message == {
        "type": "websocket.close",
        "code": 1008,
        "reason": "unauthorized",
    }


def test_ws_open_when_auth_disabled(client, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "none")
    with client.websocket_connect("/ws"):
        assert _wait_for_connections(1) >= 1


def test_cannot_write_another_users_draft(client, shotgrid_auth, user_pool, storage):
    storage.upsert_draft_note = mock.AsyncMock()
    response = client.put(
        "/playlists/10/versions/100/draft-notes/lead@studio.com",
        json={"content": "forged"},
        headers=HEADERS,
    )
    assert response.status_code == 403
    storage.upsert_draft_note.assert_not_called()


@pytest.mark.parametrize(
    "method,path,body",
    [
        (
            "post",
            "/generate-note",
            {
                "playlist_id": "45",
                "version_id": "1",
                "user_email": "artist@studio.com",
            },
        ),
        (
            "post",
            "/transcription/bot",
            {
                "platform": "google_meet",
                "meeting_id": "abc-defg-hij",
                "playlist_id": "45",
            },
        ),
        ("patch", "/versions/1/status", {"status": "apr", "playlist_id": "45"}),
    ],
)
def test_body_playlist_ids_are_access_checked(
    client, shotgrid_auth, user_pool, script_provider, storage, method, path, body
):
    user_pool.provider.get_entity.side_effect = ValueError("Entity not found")
    response = client.request(method, path, json=body, headers=HEADERS)
    assert response.status_code == 403
    user_pool.provider.get_entity.assert_called_with(
        "playlist", "45", resolve_links=False
    )


@pytest.mark.parametrize("attachment_id", ["..", ".", "a/../b", "not-a-uuid"])
def test_attachment_ids_must_be_uuids(attachment_id):
    import main

    with pytest.raises(HTTPException) as err:
        main._attachment_dir(attachment_id)
    assert err.value.status_code == 404


def test_upload_keeps_only_the_file_name(client, monkeypatch, tmp_path):
    import main

    monkeypatch.setenv("AUTH_PROVIDER", "none")
    monkeypatch.setattr(main, "ATTACHMENT_STORE_DIR", tmp_path / "store")
    response = client.post(
        "/api/attachments",
        files={"file": ("../../evil.txt", b"x", "text/plain")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "evil.txt"
    assert (tmp_path / "store" / body["id"] / "evil.txt").exists()
    assert not (tmp_path / "evil.txt").exists()


def test_cannot_list_another_users_projects(
    client, shotgrid_auth, user_pool, script_provider
):
    response = client.get("/projects/user/lead@studio.com", headers=HEADERS)
    assert response.status_code == 403
    user_pool.provider.get_projects_for_user.assert_not_called()


def test_auth_me_includes_user_id(client, shotgrid_auth):
    response = client.get("/auth/me", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["user_id"] == "187"


UUID = "8c6a2f0e-7d3b-4f1a-9e2c-5b8d1a0c3e47"


@pytest.fixture
def transcription(app):
    from main import get_transcription_provider_cached

    provider = mock.MagicMock()
    provider.get_transcript = mock.AsyncMock(return_value={"segments": []})
    provider.get_bot_status = mock.AsyncMock()
    provider.stop_bot = mock.AsyncMock(return_value=True)
    app.dependency_overrides[get_transcription_provider_cached] = lambda: provider
    return provider


@pytest.mark.parametrize(
    "attachment_id", ["/app/src", "..", "../../etc", "x", UUID.upper()]
)
def test_draft_rejects_non_uuid_attachment_ids(attachment_id):
    with pytest.raises(ValidationError):
        DraftNoteUpdate(content="x", attachment_ids=[attachment_id])


def test_draft_accepts_uuid_attachment_ids():
    assert DraftNoteUpdate(attachment_ids=[UUID]).attachment_ids == [UUID]


def test_draft_put_with_path_attachment_id_is_422(client, monkeypatch, storage):
    monkeypatch.setenv("AUTH_PROVIDER", "none")
    storage.upsert_draft_note = mock.AsyncMock()
    response = client.put(
        "/playlists/10/versions/100/draft-notes/a@b.com",
        json={"content": "x", "attachment_ids": ["/app/src"]},
        headers={"Authorization": "Bearer a@b.com"},
    )
    assert response.status_code == 422
    storage.upsert_draft_note.assert_not_called()


def test_publish_never_touches_a_path_from_a_stored_attachment_id(
    client, monkeypatch, storage, script_provider, tmp_path
):
    """A draft saved before validation may still hold a path: skip it."""
    import main

    from dna.models.draft_note import DraftNote

    monkeypatch.setenv("AUTH_PROVIDER", "none")
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "secret.txt").write_text("secret")
    monkeypatch.setattr(main, "ATTACHMENT_STORE_DIR", tmp_path / "store")

    now = datetime.now(timezone.utc)
    draft = DraftNote(
        _id="d1",
        user_email="a@b.com",
        playlist_id="10",
        version_id="100",
        content="note",
        attachment_ids=[str(victim)],
        updated_at=now,
        created_at=now,
    )
    storage.get_draft_notes_for_playlist = mock.AsyncMock(return_value=[draft])
    storage.upsert_draft_note = mock.AsyncMock()
    script_provider.publish_note.return_value = "555"
    script_provider.get_entity.return_value = None

    client.post(
        "/playlists/10/publish-notes",
        json={
            "user_email": "a@b.com",
            "targets": [{"user_email": "a@b.com", "version_id": "100"}],
        },
        headers={"Authorization": "Bearer a@b.com"},
    )

    script_provider.publish_note.assert_called_once()  # publishing really ran
    assert (victim / "secret.txt").exists()
    script_provider.attach_file_to_note.assert_not_called()


def _bearer(email):
    return {"Authorization": f"Bearer {email}"}


@pytest.fixture
def attachment_store(monkeypatch, tmp_path):
    import main

    monkeypatch.setenv("AUTH_PROVIDER", "none")
    monkeypatch.setattr(main, "ATTACHMENT_STORE_DIR", tmp_path / "store")
    (tmp_path / "store").mkdir()
    return tmp_path / "store"


def _stage_attachment(client, email):
    response = client.post(
        "/api/attachments",
        files={"file": ("paintover.png", b"png", "image/png")},
        headers=_bearer(email),
    )
    assert response.status_code == 200
    return response.json()["id"]


def test_staged_attachment_is_only_for_its_uploader(client, attachment_store):
    attachment_id = _stage_attachment(client, "a@b.com")
    url = f"/api/attachments/{attachment_id}"

    assert client.get(url, headers=_bearer("a@b.com")).status_code == 200
    assert client.get(url, headers=_bearer("c@d.com")).status_code == 404
    assert client.delete(url, headers=_bearer("c@d.com")).status_code == 404
    assert (attachment_store / attachment_id / "paintover.png").exists()

    assert client.delete(url, headers=_bearer("a@b.com")).status_code == 200
    assert not (attachment_store / attachment_id).exists()
    assert not (attachment_store / f"{attachment_id}.owner").exists()


def test_attachment_owner_is_matched_ignoring_case(client, attachment_store):
    attachment_id = _stage_attachment(client, "Artist@Studio.com")
    response = client.get(
        f"/api/attachments/{attachment_id}", headers=_bearer("artist@studio.com")
    )
    assert response.status_code == 200


def test_failed_upload_leaves_nothing_behind(client, attachment_store, monkeypatch):
    import main

    def disk_full(*_args):
        raise OSError("No space left on device")

    monkeypatch.setattr(main.shutil, "copyfileobj", disk_full)

    with pytest.raises(OSError):
        _stage_attachment(client, "a@b.com")

    assert list(attachment_store.iterdir()) == []


def test_attachment_with_no_owner_record_is_refused(client, attachment_store):
    staged_before_owners_were_recorded = attachment_store / UUID
    staged_before_owners_were_recorded.mkdir()
    (staged_before_owners_were_recorded / "old.png").write_bytes(b"png")

    response = client.get(f"/api/attachments/{UUID}", headers=_bearer("a@b.com"))

    assert response.status_code == 404


def _publish_draft(client, storage, script_provider, attachment_ids, publisher):
    from dna.models.draft_note import DraftNote

    now = datetime.now(timezone.utc)
    draft = DraftNote(
        _id="d1",
        user_email="a@b.com",
        playlist_id="10",
        version_id="100",
        content="note",
        attachment_ids=attachment_ids,
        updated_at=now,
        created_at=now,
    )
    storage.get_draft_notes_for_playlist = mock.AsyncMock(return_value=[draft])
    storage.upsert_draft_note = mock.AsyncMock()
    script_provider.publish_note.return_value = "555"
    script_provider.get_entity.return_value = None
    response = client.post(
        "/playlists/10/publish-notes",
        json={
            "user_email": publisher,
            "targets": [{"user_email": "a@b.com", "version_id": "100"}],
        },
        headers=_bearer(publisher),
    )
    script_provider.publish_note.assert_called_once()  # publishing really ran
    return response


def test_publish_uploads_the_authors_attachment_for_any_publisher(
    client, attachment_store, storage, script_provider
):
    attachment_id = _stage_attachment(client, "a@b.com")

    _publish_draft(client, storage, script_provider, [attachment_id], "lead@b.com")

    script_provider.attach_file_to_note.assert_called_once()
    assert not (attachment_store / attachment_id).exists()


def test_publish_skips_an_attachment_someone_else_staged(
    client, attachment_store, storage, script_provider
):
    """Ids show on drafts, so A could name B's file on A's own draft."""
    colleagues_file = _stage_attachment(client, "c@d.com")

    _publish_draft(client, storage, script_provider, [colleagues_file], "a@b.com")

    script_provider.attach_file_to_note.assert_not_called()
    assert (attachment_store / colleagues_file / "paintover.png").exists()


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/transcription/transcript/google_meet/abc-defg-hij"),
        ("get", "/transcription/bot/google_meet/abc-defg-hij/status"),
        ("delete", "/transcription/bot/google_meet/abc-defg-hij"),
    ],
)
def test_meeting_routes_refuse_hidden_playlist(
    client, shotgrid_auth, user_pool, storage, transcription, method, path
):
    storage.get_playlist_metadata_by_meeting_id = mock.AsyncMock(
        return_value=SimpleNamespace(playlist_id="45")
    )
    user_pool.provider.get_entity.side_effect = ValueError("Entity not found")
    response = client.request(method, path, headers=HEADERS)
    assert response.status_code == 403
    transcription.get_transcript.assert_not_called()
    transcription.stop_bot.assert_not_called()


def test_meeting_unknown_to_dna_is_404(
    client, shotgrid_auth, user_pool, storage, transcription
):
    storage.get_playlist_metadata_by_meeting_id = mock.AsyncMock(return_value=None)
    response = client.get(
        "/transcription/transcript/google_meet/abc-defg-hij", headers=HEADERS
    )
    assert response.status_code == 404
    transcription.get_transcript.assert_not_called()


def test_meeting_route_allowed_for_visible_playlist(
    app, shotgrid_auth, user_pool, storage, transcription
):
    storage.get_playlist_metadata_by_meeting_id = mock.AsyncMock(
        return_value=SimpleNamespace(playlist_id="45")
    )
    # Only access matters here; the mocked bot status is not a valid response.
    client = TestClient(app, raise_server_exceptions=False)
    client.get("/transcription/bot/google_meet/abc-defg-hij/status", headers=HEADERS)
    user_pool.provider.get_entity.assert_called_with(
        "playlist", "45", resolve_links=False
    )
    transcription.get_bot_status.assert_awaited_once()


def _socket():
    ws = mock.MagicMock()
    ws.send_text = mock.AsyncMock()
    return ws


def test_broadcast_filters_by_playlist_access():
    from dna.events.event_publisher import WebSocketManager

    async def scenario():
        manager = WebSocketManager()
        sees_45, sees_none, unfiltered = _socket(), _socket(), _socket()

        async def only_45(playlist_id):
            return playlist_id == "45"

        async def nothing(playlist_id):
            return False

        await manager.connect(sees_45, accept=False, can_see_playlist=only_45)
        await manager.connect(sees_none, accept=False, can_see_playlist=nothing)
        await manager.connect(unfiltered, accept=False)

        await manager.broadcast({"type": "transcript", "playlist_id": 45})
        await manager.broadcast(
            {"type": "bot.status_changed", "payload": {"playlist_id": "46"}}
        )
        return sees_45, sees_none, unfiltered

    sees_45, sees_none, unfiltered = asyncio.run(scenario())
    assert sees_45.send_text.call_count == 1  # playlist 45, not 46
    assert sees_none.send_text.call_count == 0
    assert unfiltered.send_text.call_count == 2


def test_broadcast_drops_an_event_with_no_playlist_for_signed_in_sockets():
    from dna.events.event_publisher import WebSocketManager

    async def scenario():
        manager = WebSocketManager()
        signed_in, auth_off = _socket(), _socket()

        async def sees_everything(playlist_id):
            return True

        await manager.connect(signed_in, accept=False, can_see_playlist=sees_everything)
        await manager.connect(auth_off, accept=False)

        await manager.broadcast({"type": "bot.status_changed", "payload": {}})
        return signed_in, auth_off

    signed_in, auth_off = asyncio.run(scenario())
    assert signed_in.send_text.call_count == 0
    assert auth_off.send_text.call_count == 1


def test_stopping_a_bot_names_its_playlist_in_the_event(
    client, monkeypatch, storage, transcription
):
    from dna.events import get_event_publisher

    monkeypatch.setenv("AUTH_PROVIDER", "none")
    storage.get_playlist_metadata_by_meeting_id = mock.AsyncMock(
        return_value=SimpleNamespace(playlist_id="45")
    )
    publisher = get_event_publisher()
    seen = []

    async def record(event_type, payload):
        seen.append(payload)

    unsubscribe = publisher.subscribe_all(record)
    try:
        response = client.delete(
            "/transcription/bot/google_meet/abc-defg-hij", headers=_bearer("a@b.com")
        )
    finally:
        unsubscribe()

    assert response.status_code == 200
    assert [payload["playlist_id"] for payload in seen] == ["45"]


def test_broadcast_fails_closed_when_check_errors():
    from dna.events.event_publisher import WebSocketManager

    async def scenario():
        manager = WebSocketManager()
        ws = _socket()

        async def broken(playlist_id):
            raise RuntimeError("tracker down")

        await manager.connect(ws, accept=False, can_see_playlist=broken)
        await manager.broadcast({"type": "transcript", "playlist_id": 45})
        return ws

    assert asyncio.run(scenario()).send_text.call_count == 0


@pytest.fixture
def ingest(monkeypatch):
    import main

    monkeypatch.setenv("AUTH_PROVIDER", "shotgrid")
    monkeypatch.setenv("PRODTRACK_PROVIDER", "shotgrid")
    monkeypatch.setattr(main, "_extension_transcription_enabled", lambda: True)
    monkeypatch.setattr(main, "_extension_key_valid", lambda key: True)
    monkeypatch.setattr(
        main, "authenticate_ws_principal", lambda token: ARTIST if token else None
    )
    service = mock.MagicMock()
    service.ingest_extension_transcript = mock.AsyncMock(return_value=1)
    monkeypatch.setattr(main, "get_transcription_service", lambda: service)
    return service


def test_ingest_refuses_hidden_playlist(client, ingest, user_pool):
    user_pool.provider.get_entity.side_effect = ValueError("Entity not found")
    with client.websocket_connect(
        "/transcription/extension/ingest?token=t&key=k"
    ) as ws:
        assert ws.receive_json()["type"] == "connected"
        ws.send_text(json.dumps({"type": "transcript", "playlist_id": 45}))
        assert ws.receive_json()["error"] == "forbidden"
    ingest.ingest_extension_transcript.assert_not_called()


def test_ingest_accepts_visible_playlist(client, ingest, user_pool):
    with client.websocket_connect(
        "/transcription/extension/ingest?token=t&key=k"
    ) as ws:
        assert ws.receive_json()["type"] == "connected"
        ws.send_text(json.dumps({"type": "transcript", "playlist_id": 45}))
        assert ws.receive_json()["type"] == "ack"
    ingest.ingest_extension_transcript.assert_called_once()


def test_generate_note_refused_for_another_user(
    client, shotgrid_auth, user_pool, script_provider, storage
):
    storage.get_user_settings = mock.AsyncMock()
    response = client.post(
        "/generate-note",
        json={"playlist_id": "45", "version_id": "1", "user_email": "lead@studio.com"},
        headers=HEADERS,
    )
    assert response.status_code == 403
    storage.get_user_settings.assert_not_called()
