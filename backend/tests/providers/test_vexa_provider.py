"""Tests for the Vexa Transcription Provider."""

import asyncio
import json
from unittest import mock

import httpx
import pytest

from dna.models.transcription import (
    BotSession,
    BotStatus,
    BotStatusEnum,
    Platform,
    Transcript,
)
from dna.transcription_providers.transcription_provider_base import (
    ProviderWebSocket,
)
from dna.transcription_providers.vexa import VexaTranscriptionProvider


def open_socket(ws) -> ProviderWebSocket:
    """A ProviderWebSocket that is already connected to ``ws``."""
    socket = ProviderWebSocket("ws://vexa/ws")
    socket._ws = ws
    socket.connections = 1
    return socket


class FakeVexaSocket:
    """One Vexa connection: yields ``messages``, then ends."""

    def __init__(self, messages=()):
        self.messages = list(messages)
        self.sent: list[dict] = []

    async def send(self, data):
        self.sent.append(json.loads(data))

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.messages:
            raise StopAsyncIteration
        return self.messages.pop(0)

    async def close(self):
        pass


@pytest.fixture
def vexa_provider():
    """Create a VexaTranscriptionProvider with mocked environment variables."""
    with mock.patch.dict(
        "os.environ",
        {
            "VEXA_API_URL": "https://api.test.vexa.ai",
            "VEXA_API_KEY": "test-api-key",
        },
    ):
        provider = VexaTranscriptionProvider()
        yield provider


class TestVexaProviderInit:
    """Tests for VexaTranscriptionProvider initialization."""

    def test_init_uses_default_url(self):
        """Test that provider uses default URL when env var not set."""
        with mock.patch.dict("os.environ", {}, clear=True):
            provider = VexaTranscriptionProvider()
            assert provider.base_url == "https://api.cloud.vexa.ai"
            assert provider.api_key == ""

    def test_init_uses_env_vars(self, vexa_provider):
        """Test that provider uses environment variables."""
        assert vexa_provider.base_url == "https://api.test.vexa.ai"
        assert vexa_provider.api_key == "test-api-key"

    def test_init_internal_state(self, vexa_provider):
        """Test that internal state is initialized correctly."""
        assert vexa_provider._client is None
        assert vexa_provider._ws is None
        assert vexa_provider._ws_task is None
        assert vexa_provider._subscribed_meetings == {}
        assert vexa_provider._meeting_id_to_key == {}
        assert vexa_provider._pending_subscriptions == []


class TestVexaProviderWsUrl:
    """Tests for ws_url property."""

    def test_ws_url_converts_https_to_wss(self, vexa_provider):
        """Test that https is converted to wss."""
        vexa_provider.base_url = "https://api.test.vexa.ai"
        assert vexa_provider.ws_url == "wss://api.test.vexa.ai/ws"

    def test_ws_url_converts_http_to_ws(self, vexa_provider):
        """Test that http is converted to ws."""
        vexa_provider.base_url = "http://localhost:8000"
        assert vexa_provider.ws_url == "ws://localhost:8000/ws"

    def test_ws_url_handles_trailing_slash(self, vexa_provider):
        """Test that trailing slash is handled."""
        vexa_provider.base_url = "https://api.test.vexa.ai/"
        assert vexa_provider.ws_url == "wss://api.test.vexa.ai/ws"

    def test_ws_url_defaults_to_wss(self, vexa_provider):
        """Test that URL without protocol defaults to wss."""
        vexa_provider.base_url = "api.test.vexa.ai"
        assert vexa_provider.ws_url == "wss://api.test.vexa.ai/ws"


class TestVexaProviderClient:
    """Tests for client property."""

    def test_client_creates_client_on_first_access(self, vexa_provider):
        """Test that client is created on first access."""
        assert vexa_provider._client is None
        client = vexa_provider.client
        assert client is not None
        assert isinstance(client, httpx.AsyncClient)
        assert vexa_provider._client is client

    def test_client_returns_same_client_on_subsequent_access(self, vexa_provider):
        """Test that same client is returned on subsequent access."""
        client1 = vexa_provider.client
        client2 = vexa_provider.client
        assert client1 is client2


class TestDispatchBot:
    """Tests for dispatch_bot method."""

    @pytest.mark.asyncio
    async def test_dispatch_bot_success(self, vexa_provider):
        """Test successful bot dispatch."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"meeting_id": 12345}
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.post.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.dispatch_bot(
            platform=Platform.GOOGLE_MEET,
            meeting_id="abc-defg-hij",
            playlist_id="42",
        )

        assert isinstance(result, BotSession)
        assert result.platform == Platform.GOOGLE_MEET
        assert result.meeting_id == "abc-defg-hij"
        assert result.playlist_id == "42"
        assert result.status == BotStatusEnum.JOINING
        assert result.vexa_meeting_id == 12345

        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        assert call_args[0][0] == "/bots"
        payload = call_args[1]["json"]
        assert payload["platform"] == "google_meet"
        assert payload["native_meeting_id"] == "abc-defg-hij"

    @pytest.mark.asyncio
    async def test_dispatch_bot_with_optional_params(self, vexa_provider):
        """Test bot dispatch with optional parameters."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"id": 99999}
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.post.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.dispatch_bot(
            platform=Platform.TEAMS,
            meeting_id="teams-meeting-123",
            playlist_id="100",
            passcode="1234",
            bot_name="DNA Bot",
            language="en-US",
        )

        assert result.bot_name == "DNA Bot"
        assert result.language == "en-US"
        assert result.vexa_meeting_id == 99999

        call_args = mock_client.post.call_args
        payload = call_args[1]["json"]
        assert payload["passcode"] == "1234"
        assert payload["bot_name"] == "DNA Bot"
        assert payload["language"] == "en-US"

    @pytest.mark.asyncio
    async def test_dispatch_bot_surfaces_vexa_error_body(self, vexa_provider):
        """A rejected dispatch carries Vexa's response body in the error."""
        request = httpx.Request("POST", "https://vexa.test/bots")
        error_response = httpx.Response(
            400, request=request, text='{"detail":"Invalid meeting"}'
        )

        mock_client = mock.AsyncMock()
        mock_client.post.return_value = error_response
        vexa_provider._client = mock_client

        with pytest.raises(ValueError, match="Invalid meeting"):
            await vexa_provider.dispatch_bot(
                platform=Platform.ZOOM,
                meeting_id="81234567890",
                playlist_id="7",
            )

    @staticmethod
    def _mock_dispatch_client(vexa_provider):
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"id": 555}
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.post.return_value = mock_response
        vexa_provider._client = mock_client
        return mock_client

    @pytest.mark.asyncio
    async def test_dispatch_bot_zoom_forwards_meeting_url(self, vexa_provider):
        """Zoom dispatch forwards the pasted link untouched."""
        mock_client = self._mock_dispatch_client(vexa_provider)
        link = "https://us05web.zoom.us/j/81234567890?pwd=aBcD1234.1"

        result = await vexa_provider.dispatch_bot(
            platform=Platform.ZOOM,
            meeting_id="81234567890",
            playlist_id="7",
            passcode="aBcD1234.1",
            meeting_url=link,
        )

        assert result.platform == Platform.ZOOM
        assert result.meeting_id == "81234567890"
        assert result.vexa_meeting_id == 555

        payload = mock_client.post.call_args[1]["json"]
        assert payload == {
            "platform": "zoom",
            "native_meeting_id": "81234567890",
            "meeting_url": link,
            "passcode": "aBcD1234.1",
        }

    @pytest.mark.asyncio
    async def test_dispatch_bot_zoom_bare_id_builds_url(self, vexa_provider):
        """Without a link, Zoom dispatch builds one carrying the passcode."""
        mock_client = self._mock_dispatch_client(vexa_provider)

        await vexa_provider.dispatch_bot(
            platform=Platform.ZOOM,
            meeting_id="81234567890",
            playlist_id="7",
            passcode="H0n Pme",
        )

        payload = mock_client.post.call_args[1]["json"]
        assert payload["meeting_url"] == "https://zoom.us/j/81234567890?pwd=H0n+Pme"
        assert payload["passcode"] == "H0n Pme"

    @pytest.mark.asyncio
    async def test_dispatch_bot_zoom_bare_id_without_passcode(self, vexa_provider):
        mock_client = self._mock_dispatch_client(vexa_provider)

        await vexa_provider.dispatch_bot(
            platform=Platform.ZOOM, meeting_id="81234567890", playlist_id="7"
        )

        payload = mock_client.post.call_args[1]["json"]
        assert payload["meeting_url"] == "https://zoom.us/j/81234567890"
        assert "passcode" not in payload

    @pytest.mark.asyncio
    async def test_dispatch_bot_zoom_link_without_pwd_gets_passcode(
        self, vexa_provider
    ):
        """A typed passcode is added as ``pwd`` to a link that lacks one."""
        mock_client = self._mock_dispatch_client(vexa_provider)

        await vexa_provider.dispatch_bot(
            platform=Platform.ZOOM,
            meeting_id="82581444975",
            playlist_id="7",
            passcode="H0nPme",
            meeting_url="https://us05web.zoom.us/j/82581444975?omn=123",
        )

        payload = mock_client.post.call_args[1]["json"]
        assert (
            payload["meeting_url"]
            == "https://us05web.zoom.us/j/82581444975?omn=123&pwd=H0nPme"
        )


class TestStopBot:
    """Tests for stop_bot method."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status_code", [200, 202, 204])
    async def test_stop_bot_success(self, vexa_provider, status_code):
        """Test that any 2xx answer counts as a successful stop."""
        mock_client = mock.AsyncMock()
        mock_client.delete.return_value = httpx.Response(status_code)
        vexa_provider._client = mock_client

        result = await vexa_provider.stop_bot(Platform.GOOGLE_MEET, "abc-defg-hij")

        assert result is True
        mock_client.delete.assert_called_once_with("/bots/google_meet/abc-defg-hij")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status_code", [404, 500])
    async def test_stop_bot_failure(self, vexa_provider, status_code):
        """Test that a 4xx or 5xx answer reports a failed stop."""
        mock_client = mock.AsyncMock()
        mock_client.delete.return_value = httpx.Response(status_code)
        vexa_provider._client = mock_client

        result = await vexa_provider.stop_bot(Platform.TEAMS, "unknown-meeting")

        assert result is False


class TestGetBotStatus:
    """Tests for get_bot_status method."""

    @pytest.mark.asyncio
    async def test_get_bot_status_found(self, vexa_provider):
        """Test getting status when meeting is found."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {
            "meetings": [
                {
                    "platform": "google_meet",
                    "native_meeting_id": "abc-defg-hij",
                    "status": "active",
                }
            ]
        }
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_bot_status(
            Platform.GOOGLE_MEET, "abc-defg-hij"
        )

        assert isinstance(result, BotStatus)
        assert result.platform == Platform.GOOGLE_MEET
        assert result.meeting_id == "abc-defg-hij"
        assert result.status == BotStatusEnum.IN_CALL
        assert result.message == "active"

    @pytest.mark.asyncio
    async def test_get_bot_status_not_found(self, vexa_provider):
        """Test getting status when meeting is not found."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"meetings": []}
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_bot_status(Platform.TEAMS, "unknown-meeting")

        assert result.status == BotStatusEnum.IDLE
        assert result.message == "Meeting not found"

    @pytest.mark.asyncio
    async def test_get_bot_status_various_statuses(self, vexa_provider):
        """Test status mapping for various Vexa statuses."""
        status_mappings = [
            ("requested", BotStatusEnum.JOINING),
            ("joining", BotStatusEnum.JOINING),
            ("awaiting_admission", BotStatusEnum.WAITING_ROOM),
            ("active", BotStatusEnum.IN_CALL),
            ("in_call", BotStatusEnum.IN_CALL),
            ("transcribing", BotStatusEnum.TRANSCRIBING),
            ("recording", BotStatusEnum.TRANSCRIBING),
            ("failed", BotStatusEnum.FAILED),
            ("stopped", BotStatusEnum.STOPPED),
            ("completed", BotStatusEnum.COMPLETED),
            ("ended", BotStatusEnum.COMPLETED),
            ("unknown_status", BotStatusEnum.IDLE),
        ]

        for vexa_status, expected_status in status_mappings:
            mock_response = mock.MagicMock()
            mock_response.json.return_value = {
                "meetings": [
                    {
                        "platform": "google_meet",
                        "native_meeting_id": "test-meeting",
                        "status": vexa_status,
                    }
                ]
            }
            mock_response.raise_for_status = mock.MagicMock()

            mock_client = mock.AsyncMock()
            mock_client.get.return_value = mock_response
            vexa_provider._client = mock_client

            result = await vexa_provider.get_bot_status(
                Platform.GOOGLE_MEET, "test-meeting"
            )
            assert result.status == expected_status, f"Failed for status: {vexa_status}"

    @pytest.mark.asyncio
    async def test_get_bot_status_http_error(self, vexa_provider):
        """Test handling HTTP errors."""
        mock_client = mock.AsyncMock()
        mock_response = mock.MagicMock()
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Error", request=mock.MagicMock(), response=mock.MagicMock()
        )
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_bot_status(
            Platform.GOOGLE_MEET, "test-meeting"
        )

        assert result.status == BotStatusEnum.IDLE
        assert result.message == "Failed to get status"

    @pytest.mark.asyncio
    async def test_get_bot_status_general_exception(self, vexa_provider):
        """Test handling general exceptions."""
        mock_client = mock.AsyncMock()
        mock_client.get.side_effect = Exception("Connection failed")
        vexa_provider._client = mock_client

        result = await vexa_provider.get_bot_status(
            Platform.GOOGLE_MEET, "test-meeting"
        )

        assert result.status == BotStatusEnum.IDLE
        assert "Connection failed" in result.message


class TestGetTranscript:
    """Tests for get_transcript method."""

    @pytest.mark.asyncio
    async def test_get_transcript_success(self, vexa_provider):
        """Test successful transcript retrieval."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {
            "segments": [
                {
                    "text": "Hello everyone",
                    "speaker": "John",
                    "start_time": 0.0,
                    "end_time": 1.5,
                },
                {
                    "text": "Welcome to the meeting",
                    "speaker": "Jane",
                    "start_time": 2.0,
                    "end_time": 4.0,
                },
            ],
            "language": "en",
            "duration": 120.5,
        }
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_transcript(
            Platform.GOOGLE_MEET, "abc-defg-hij"
        )

        assert isinstance(result, Transcript)
        assert result.platform == Platform.GOOGLE_MEET
        assert result.meeting_id == "abc-defg-hij"
        assert len(result.segments) == 2
        assert result.segments[0].text == "Hello everyone"
        assert result.segments[0].speaker == "John"
        assert result.language == "en"
        assert result.duration == 120.5

        mock_client.get.assert_called_once_with("/transcripts/google_meet/abc-defg-hij")

    @pytest.mark.asyncio
    async def test_get_transcript_empty_segments(self, vexa_provider):
        """Test transcript with no segments."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {
            "segments": [],
            "language": "en",
        }
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_transcript(Platform.TEAMS, "teams-meeting")

        assert result.segments == []


class TestGetActiveBots:
    """Tests for get_active_bots method."""

    @pytest.mark.asyncio
    async def test_get_active_bots_success(self, vexa_provider):
        """Test successful active bots retrieval."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {
            "running_bots": [
                {
                    "platform": "google_meet",
                    "native_meeting_id": "abc-123",
                    "status": "active",
                },
                {
                    "platform": "teams",
                    "native_meeting_id": "def-456",
                    "status": "transcribing",
                },
            ]
        }
        mock_response.raise_for_status = mock.MagicMock()

        mock_client = mock.AsyncMock()
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_active_bots()

        assert len(result) == 2
        assert result[0]["platform"] == "google_meet"
        assert result[1]["platform"] == "teams"
        mock_client.get.assert_called_once_with("/bots/status")

    @pytest.mark.asyncio
    async def test_get_active_bots_http_error(self, vexa_provider):
        """Test handling HTTP errors."""
        mock_client = mock.AsyncMock()
        mock_response = mock.MagicMock()
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Error", request=mock.MagicMock(), response=mock.MagicMock()
        )
        mock_client.get.return_value = mock_response
        vexa_provider._client = mock_client

        result = await vexa_provider.get_active_bots()

        assert result == []

    @pytest.mark.asyncio
    async def test_get_active_bots_general_exception(self, vexa_provider):
        """Test handling general exceptions."""
        mock_client = mock.AsyncMock()
        mock_client.get.side_effect = Exception("Network error")
        vexa_provider._client = mock_client

        result = await vexa_provider.get_active_bots()

        assert result == []


class TestRegisterMeetingIdMapping:
    """Tests for register_meeting_id_mapping method."""

    def test_register_meeting_id_mapping(self, vexa_provider):
        """Test registering a meeting ID mapping."""
        vexa_provider.register_meeting_id_mapping(123, "google_meet", "abc-defg-hij")

        assert vexa_provider._meeting_id_to_key[123] == "google_meet:abc-defg-hij"

    def test_register_multiple_mappings(self, vexa_provider):
        """Test registering multiple mappings."""
        vexa_provider.register_meeting_id_mapping(1, "google_meet", "meet-1")
        vexa_provider.register_meeting_id_mapping(2, "teams", "teams-2")

        assert vexa_provider._meeting_id_to_key[1] == "google_meet:meet-1"
        assert vexa_provider._meeting_id_to_key[2] == "teams:teams-2"


class TestWebSocketHandlers:
    """Tests for WebSocket message handlers."""

    @pytest.mark.asyncio
    async def test_handle_ws_message_subscribed(self, vexa_provider):
        """Test handling subscribed message."""
        vexa_provider._pending_subscriptions = ["google_meet:abc-123"]

        await vexa_provider._handle_ws_message(
            {"type": "subscribed", "meetings": [{"id": 456}]}
        )

        assert vexa_provider._meeting_id_to_key[456] == "google_meet:abc-123"
        assert vexa_provider._pending_subscriptions == []

    @pytest.mark.asyncio
    async def test_handle_ws_message_subscribed_with_int_meeting(self, vexa_provider):
        """Test handling subscribed message with integer meeting ID."""
        vexa_provider._pending_subscriptions = ["teams:teams-meeting"]

        await vexa_provider._handle_ws_message(
            {"type": "subscribed", "meetings": [789]}
        )

        assert vexa_provider._meeting_id_to_key[789] == "teams:teams-meeting"

    @pytest.mark.asyncio
    async def test_handle_ws_message_error(self, vexa_provider):
        """Test handling error message (should log but not raise)."""
        await vexa_provider._handle_ws_message({"type": "error", "error": "Test error"})

    @pytest.mark.asyncio
    async def test_handle_ws_message_pong(self, vexa_provider):
        """Test handling pong message (should be ignored)."""
        await vexa_provider._handle_ws_message({"type": "pong"})

    @pytest.mark.asyncio
    async def test_handle_ws_message_transcript(self, vexa_provider):
        """Test handling the new flat `transcript` frame from Vexa WS."""
        callback_called = False
        callback_event = None
        callback_data = {}

        async def callback(event_type, data):
            nonlocal callback_called, callback_event, callback_data
            callback_called = True
            callback_event = event_type
            callback_data = data

        vexa_provider._meeting_id_to_key[100] = "google_meet:abc-123"
        vexa_provider._subscribed_meetings["google_meet:abc-123"] = callback

        confirmed = [{"segment_id": "s1", "text": "Hello"}]
        pending = [{"segment_id": "s2", "text": "world"}]
        await vexa_provider._handle_ws_message(
            {
                "type": "transcript",
                "meeting": {"id": 100},
                "speaker": "Alice",
                "confirmed": confirmed,
                "pending": pending,
                "ts": "2026-04-20T19:00:00.000Z",
            }
        )

        assert callback_called
        assert callback_event == "transcript.updated"
        assert callback_data["platform"] == "google_meet"
        assert callback_data["meeting_id"] == "abc-123"
        assert callback_data["speaker"] == "Alice"
        assert callback_data["confirmed"] == confirmed
        assert callback_data["pending"] == pending
        assert callback_data["ts"] == "2026-04-20T19:00:00.000Z"

    @pytest.mark.asyncio
    async def test_handle_ws_message_transcript_defaults_empty_lists(
        self, vexa_provider
    ):
        """Missing `confirmed`/`pending` keys default to empty lists."""
        callback_data = {}

        async def callback(event_type, data):
            callback_data.update(data)

        vexa_provider._meeting_id_to_key[100] = "google_meet:abc-123"
        vexa_provider._subscribed_meetings["google_meet:abc-123"] = callback

        await vexa_provider._handle_ws_message(
            {"type": "transcript", "meeting": {"id": 100}}
        )

        assert callback_data["confirmed"] == []
        assert callback_data["pending"] == []

    @pytest.mark.asyncio
    async def test_handle_ws_message_transcript_unknown_meeting(self, vexa_provider):
        """Test handling transcript for unknown meeting."""
        await vexa_provider._handle_ws_message(
            {
                "type": "transcript",
                "meeting": {"id": 999},
                "confirmed": [],
                "pending": [],
            }
        )

    @pytest.mark.asyncio
    async def test_handle_ws_message_transcript_no_callback(self, vexa_provider):
        """Test handling transcript with no registered callback."""
        vexa_provider._meeting_id_to_key[100] = "google_meet:abc-123"

        await vexa_provider._handle_ws_message(
            {
                "type": "transcript",
                "meeting": {"id": 100},
                "confirmed": [],
                "pending": [],
            }
        )

    @pytest.mark.asyncio
    async def test_handle_ws_message_meeting_status(self, vexa_provider):
        """Test handling meeting.status message."""
        callback_called = False

        async def callback(event_type, data):
            nonlocal callback_called
            callback_called = True

        vexa_provider._subscribed_meetings["google_meet:abc-123"] = callback

        await vexa_provider._handle_ws_message(
            {
                "type": "meeting.status",
                "meeting": {
                    "id": 200,
                    "platform": "google_meet",
                    "native_id": "abc-123",
                },
                "payload": {"status": "active"},
                "ts": "2024-01-01T00:00:00Z",
            }
        )

        assert callback_called
        assert vexa_provider._meeting_id_to_key[200] == "google_meet:abc-123"

    @pytest.mark.asyncio
    async def test_handle_ws_message_zoom_status_then_transcript(self, vexa_provider):
        """Zoom status maps the internal ID so later transcripts route back."""
        events = []

        async def callback(event_type, data):
            events.append((event_type, data))

        vexa_provider._subscribed_meetings["zoom:81234567890"] = callback

        await vexa_provider._handle_ws_message(
            {
                "type": "meeting.status",
                "meeting": {
                    "id": 300,
                    "platform": "zoom",
                    "native_id": "81234567890",
                },
                "payload": {"status": "awaiting_admission"},
            }
        )
        await vexa_provider._handle_ws_message(
            {
                "type": "transcript",
                "meeting": {"id": 300},
                "confirmed": [{"segment_id": "z1", "text": "Hi"}],
            }
        )

        assert vexa_provider._meeting_id_to_key[300] == "zoom:81234567890"
        assert events[0][0] == "bot.status_changed"
        assert events[0][1]["status"] == "waiting_room"
        assert events[1][0] == "transcript.updated"
        assert events[1][1]["platform"] == "zoom"
        assert events[1][1]["meeting_id"] == "81234567890"

    @pytest.mark.asyncio
    async def test_handle_ws_message_meeting_status_no_callback(self, vexa_provider):
        """Test handling meeting.status without callback."""
        await vexa_provider._handle_ws_message(
            {
                "type": "meeting.status",
                "meeting": {
                    "id": 200,
                    "platform": "google_meet",
                    "native_id": "abc-123",
                },
                "payload": {"status": "active"},
            }
        )

    @pytest.mark.asyncio
    async def test_handle_ws_message_meeting_status_empty_key(self, vexa_provider):
        """Test handling meeting.status with empty platform/native_id."""
        await vexa_provider._handle_ws_message(
            {
                "type": "meeting.status",
                "meeting": {"id": 200, "platform": "", "native_id": ""},
                "payload": {"status": "active"},
            }
        )

        assert 200 not in vexa_provider._meeting_id_to_key

    @pytest.mark.asyncio
    async def test_handle_ws_message_unhandled_type(self, vexa_provider):
        """Test handling unhandled message type."""
        await vexa_provider._handle_ws_message({"type": "unknown.type"})


class TestSubscribeToMeeting:
    """Tests for subscribe_to_meeting method."""

    @pytest.mark.asyncio
    async def test_subscribe_to_meeting(self, vexa_provider):
        """Test subscribing to a meeting."""
        mock_ws = mock.AsyncMock()
        vexa_provider._ws = open_socket(mock_ws)

        async def dummy_callback(event_type, data):
            pass

        with mock.patch.object(
            vexa_provider, "_ensure_ws_connection", new_callable=mock.AsyncMock
        ):
            await vexa_provider.subscribe_to_meeting(
                "google_meet", "abc-123", dummy_callback
            )

        assert "google_meet:abc-123" in vexa_provider._subscribed_meetings
        assert "google_meet:abc-123" in vexa_provider._pending_subscriptions
        mock_ws.send.assert_called_once()
        sent_msg = json.loads(mock_ws.send.call_args[0][0])
        assert sent_msg["action"] == "subscribe"
        assert sent_msg["meetings"][0]["platform"] == "google_meet"
        assert sent_msg["meetings"][0]["native_id"] == "abc-123"


class TestUnsubscribeFromMeeting:
    """Tests for unsubscribe_from_meeting method."""

    @pytest.mark.asyncio
    async def test_unsubscribe_from_meeting(self, vexa_provider):
        """Test unsubscribing from a meeting."""
        mock_ws = mock.AsyncMock()
        vexa_provider._ws = open_socket(mock_ws)

        async def dummy_callback(event_type, data):
            pass

        vexa_provider._subscribed_meetings["google_meet:abc-123"] = dummy_callback

        await vexa_provider.unsubscribe_from_meeting("google_meet", "abc-123")

        assert "google_meet:abc-123" not in vexa_provider._subscribed_meetings
        mock_ws.send.assert_called_once()
        sent_msg = json.loads(mock_ws.send.call_args[0][0])
        assert sent_msg["action"] == "unsubscribe"

    @pytest.mark.asyncio
    async def test_unsubscribe_from_meeting_closed_connection(self, vexa_provider):
        """Test unsubscribing when connection is closed."""
        mock_ws = mock.AsyncMock()
        vexa_provider._ws = open_socket(mock_ws)
        await vexa_provider._ws.close()
        mock_ws.reset_mock()

        vexa_provider._subscribed_meetings["google_meet:abc-123"] = lambda: None

        await vexa_provider.unsubscribe_from_meeting("google_meet", "abc-123")

        assert "google_meet:abc-123" not in vexa_provider._subscribed_meetings
        mock_ws.send.assert_not_called()

    @pytest.mark.asyncio
    async def test_unsubscribe_from_meeting_no_connection(self, vexa_provider):
        """Test unsubscribing when there is no connection."""
        vexa_provider._subscribed_meetings["google_meet:abc-123"] = lambda: None

        await vexa_provider.unsubscribe_from_meeting("google_meet", "abc-123")

        assert "google_meet:abc-123" not in vexa_provider._subscribed_meetings


class TestClose:
    """Tests for close method."""

    @pytest.mark.asyncio
    async def test_close_cleans_up_all_resources(self, vexa_provider):
        """Test that close cleans up all resources."""
        mock_ws = mock.AsyncMock()
        mock_client = mock.AsyncMock()

        async def cancelled_coro():
            raise asyncio.CancelledError()

        mock_ws_task = asyncio.create_task(cancelled_coro())
        await asyncio.sleep(0)

        vexa_provider._ws_task = mock_ws_task
        vexa_provider._ws = open_socket(mock_ws)
        vexa_provider._client = mock_client

        await vexa_provider.close()

        mock_ws.close.assert_called_once()
        mock_client.aclose.assert_called_once()

        assert vexa_provider._ws_task is None
        assert vexa_provider._ws is None
        assert vexa_provider._client is None

    @pytest.mark.asyncio
    async def test_close_handles_no_resources(self, vexa_provider):
        """Test that close handles case when no resources exist."""
        await vexa_provider.close()


class TestWsSession:
    """Tests for the WebSocket session and reconnection."""

    @pytest.mark.asyncio
    async def test_session_dispatches_messages_and_skips_bad_json(self, vexa_provider):
        ws = FakeVexaSocket(["not valid json", json.dumps({"type": "pong"})])
        with mock.patch.object(
            vexa_provider, "_handle_ws_message", new_callable=mock.AsyncMock
        ) as handle:
            await vexa_provider._ws_session(open_socket(ws))

        handle.assert_awaited_once_with({"type": "pong"})
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_dropped_connection_reconnects_and_resubscribes(self, vexa_provider):
        first, second = FakeVexaSocket(), FakeVexaSocket()
        sockets = [first, second]

        async def connect(url, **kwargs):
            if not sockets:
                raise OSError("connection refused")
            return sockets.pop(0)

        async def dummy_callback(event_type, data):
            pass

        vexa_provider._subscribed_meetings["google_meet:abc-123"] = dummy_callback
        socket = ProviderWebSocket("ws://vexa/ws", connect=connect, delays=(0.0,))
        await socket.run(vexa_provider._ws_session, vexa_provider._ws_dropped)

        assert first.sent == []
        assert second.sent == [
            {
                "action": "subscribe",
                "meetings": [{"platform": "google_meet", "native_id": "abc-123"}],
            }
        ]
        assert not socket.is_open
