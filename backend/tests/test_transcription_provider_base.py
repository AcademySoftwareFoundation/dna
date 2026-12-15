"""Tests for the Transcription Provider Base."""

from datetime import datetime, timezone
from unittest import mock

import pytest

from dna.models.stored_segment import StoredSegment
from dna.models.transcription import (
    AUTO_DETECT_LANGUAGE,
    DEFAULT_TRANSCRIPTION_LANGUAGE,
    DEFAULT_TRANSCRIPTION_LANGUAGES,
    MeetingMode,
    Platform,
)
from dna.transcription_providers.transcription_provider_base import (
    SERVER_CLOSED,
    SERVER_UNREACHABLE,
    ProviderWebSocket,
    TranscriptionProviderBase,
    get_transcription_provider,
)


class TestTranscriptionProviderBase:
    """Tests for TranscriptionProviderBase class."""

    def test_init(self):
        """Test that TranscriptionProviderBase can be instantiated."""
        provider = TranscriptionProviderBase()
        assert provider is not None

    @pytest.mark.asyncio
    async def test_get_transcription_languages_defaults_to_static_list(self):
        """The base answer is the static Whisper subset; providers override it."""
        provider = TranscriptionProviderBase()
        response = await provider.get_transcription_languages()

        assert response.languages == DEFAULT_TRANSCRIPTION_LANGUAGES
        assert response.default == DEFAULT_TRANSCRIPTION_LANGUAGE
        codes = [lang.code for lang in response.languages]
        assert response.default in codes
        assert AUTO_DETECT_LANGUAGE in codes

    @pytest.mark.asyncio
    async def test_get_transcription_languages_returns_a_copy(self):
        """Callers mutating the response must not leak into the module constant."""
        provider = TranscriptionProviderBase()
        response = await provider.get_transcription_languages()
        response.languages.clear()

        assert len(DEFAULT_TRANSCRIPTION_LANGUAGES) > 0

    def test_build_transcript_text_empty(self):
        assert TranscriptionProviderBase.build_transcript_text([]) == (
            "No transcript available."
        )

    def test_build_transcript_text_from_segments(self):
        now = datetime.now(timezone.utc)
        segments = [
            StoredSegment(
                id="seg1",
                segment_id="seg1",
                playlist_id="1",
                version_id="1",
                text="Hello",
                speaker="Alice",
                absolute_start_time="2024-01-01T00:00:00Z",
                absolute_end_time="2024-01-01T00:00:01Z",
                created_at=now,
                updated_at=now,
            ),
            StoredSegment(
                id="seg2",
                segment_id="seg2",
                playlist_id="1",
                version_id="1",
                text="Hi there",
                speaker=None,
                absolute_start_time="2024-01-01T00:00:01Z",
                absolute_end_time="2024-01-01T00:00:02Z",
                created_at=now,
                updated_at=now,
            ),
        ]
        out = TranscriptionProviderBase.build_transcript_text(segments)
        assert out == "Alice: Hello\nUnknown: Hi there"

    @pytest.mark.asyncio
    async def test_dispatch_bot_raises_not_implemented(self):
        """Test that dispatch_bot raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.dispatch_bot(
                Platform.GOOGLE_MEET, "meeting-id", 1, None, None, None
            )

    @pytest.mark.asyncio
    async def test_stop_bot_raises_not_implemented(self):
        """Test that stop_bot raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.stop_bot(Platform.GOOGLE_MEET, "meeting-id")

    @pytest.mark.asyncio
    async def test_get_bot_status_raises_not_implemented(self):
        """Test that get_bot_status raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_bot_status(Platform.GOOGLE_MEET, "meeting-id")

    @pytest.mark.asyncio
    async def test_get_transcript_raises_not_implemented(self):
        """Test that get_transcript raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_transcript(Platform.GOOGLE_MEET, "meeting-id")

    @pytest.mark.asyncio
    async def test_subscribe_to_meeting_raises_not_implemented(self):
        """Test that subscribe_to_meeting raises NotImplementedError."""
        provider = TranscriptionProviderBase()

        async def callback(event_type, data):
            pass

        with pytest.raises(NotImplementedError):
            await provider.subscribe_to_meeting("google_meet", "meeting-id", callback)

    @pytest.mark.asyncio
    async def test_unsubscribe_from_meeting_raises_not_implemented(self):
        """Test that unsubscribe_from_meeting raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.unsubscribe_from_meeting("google_meet", "meeting-id")

    @pytest.mark.asyncio
    async def test_get_active_bots_raises_not_implemented(self):
        """Test that get_active_bots raises NotImplementedError."""
        provider = TranscriptionProviderBase()
        with pytest.raises(NotImplementedError):
            await provider.get_active_bots()

    def test_register_meeting_id_mapping_does_nothing(self):
        """Test that register_meeting_id_mapping does nothing by default."""
        provider = TranscriptionProviderBase()
        provider.register_meeting_id_mapping(1, "google_meet", "meeting-id")

    @pytest.mark.asyncio
    async def test_close_does_nothing(self):
        """Test that close does nothing by default."""
        provider = TranscriptionProviderBase()
        await provider.close()


class TestGetTranscriptionProvider:
    """Tests for get_transcription_provider factory function."""

    def test_returns_vexa_provider_by_default(self):
        """Test that factory returns VexaTranscriptionProvider by default."""
        with mock.patch.dict("os.environ", {}, clear=True):
            from dna.transcription_providers.vexa import VexaTranscriptionProvider

            provider = get_transcription_provider()
            assert isinstance(provider, VexaTranscriptionProvider)

    def test_returns_vexa_provider_when_configured(self):
        """Test that factory returns VexaTranscriptionProvider when configured."""
        with mock.patch.dict("os.environ", {"TRANSCRIPTION_PROVIDER": "vexa"}):
            from dna.transcription_providers.vexa import VexaTranscriptionProvider

            provider = get_transcription_provider()
            assert isinstance(provider, VexaTranscriptionProvider)

    def test_raises_error_for_unknown_provider(self):
        """Test that factory raises ValueError for unknown provider."""
        with mock.patch.dict("os.environ", {"TRANSCRIPTION_PROVIDER": "unknown"}):
            with pytest.raises(ValueError, match="Unknown transcription provider"):
                get_transcription_provider()


class TestInRoomProvider:
    """In-room meetings have their own provider, chosen separately."""

    def test_in_room_mode_returns_whisperlivekit_by_default(self):
        from dna.transcription_providers.whisperlivekit import (
            WhisperLiveKitTranscriptionProvider,
        )

        with mock.patch.dict("os.environ", {"TRANSCRIPTION_PROVIDER": "vexa"}):
            provider = get_transcription_provider(MeetingMode.IN_ROOM)
        assert isinstance(provider, WhisperLiveKitTranscriptionProvider)

    def test_raises_error_for_unknown_in_room_provider(self):
        with mock.patch.dict("os.environ", {"IN_ROOM_TRANSCRIPTION_PROVIDER": "nope"}):
            with pytest.raises(
                ValueError, match="Unknown in-room transcription provider"
            ):
                get_transcription_provider(MeetingMode.IN_ROOM)

    @pytest.mark.asyncio
    async def test_a_provider_without_audio_streams_says_so(self):
        async def noop(*args):
            return None

        with pytest.raises(NotImplementedError):
            await TranscriptionProviderBase().open_audio_stream("s1", noop, noop)

    @pytest.mark.asyncio
    async def test_audio_stream_base_is_abstract(self):
        from dna.transcription_providers.transcription_provider_base import (
            AudioStream,
        )

        stream = AudioStream()
        with pytest.raises(NotImplementedError):
            await stream.start()
        with pytest.raises(NotImplementedError):
            stream.feed(b"")
        with pytest.raises(NotImplementedError):
            await stream.stop()


class TestProviderWebSocket:
    """Tests for the WebSocket helper the providers share."""

    class Socket:
        def __init__(self, messages=()):
            self.messages = list(messages)
            self.closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.messages:
                raise StopAsyncIteration
            return self.messages.pop(0)

        async def close(self):
            self.closed = True

    @pytest.mark.asyncio
    async def test_messages_yields_only_json_objects(self):
        ws = self.Socket(['{"a": 1}', "nope", "[1]", b"\xff", '{"b": 2}'])
        calls = []

        async def connect(url, **kwargs):
            calls.append({"url": url, **kwargs})
            return ws

        socket = ProviderWebSocket("ws://x", {"Authorization": "t"}, connect)
        await socket.open()

        assert [m async for m in socket.messages()] == [{"a": 1}, {"b": 2}]
        assert calls == [
            {"url": "ws://x", "max_size": None, "extra_headers": {"Authorization": "t"}}
        ]
        await socket.close()
        assert ws.closed and not socket.is_open

    @pytest.mark.asyncio
    async def test_run_reconnects_then_gives_up(self):
        sockets = [self.Socket(), self.Socket()]
        drops = []

        async def connect(url, **kwargs):
            if not sockets:
                raise OSError("refused")
            return sockets.pop(0)

        async def session(socket):
            async for _ in socket.messages():
                pass

        async def on_drop(reason, retrying):
            drops.append((reason, retrying))
            return True

        socket = ProviderWebSocket("ws://x", connect=connect, delays=(0.0, 0.0))
        await socket.run(session, on_drop)

        assert drops == [
            (SERVER_CLOSED, True),
            (SERVER_CLOSED, True),
            (SERVER_UNREACHABLE, False),
        ]
        assert socket.connections == 2

    @pytest.mark.asyncio
    async def test_run_stops_when_on_drop_says_so_and_raises_fatal(self):
        async def connect(url, **kwargs):
            return self.Socket()

        async def on_drop(reason, retrying):
            return False

        async def quiet(socket):
            return None

        async def refused(socket):
            raise ValueError("no")

        socket = ProviderWebSocket("ws://x", connect=connect, delays=(0.0,))
        await socket.run(quiet, on_drop)
        assert socket.connections == 1

        with pytest.raises(ValueError):
            await socket.run(refused, on_drop, fatal=(ValueError,))
        assert not socket.is_open
