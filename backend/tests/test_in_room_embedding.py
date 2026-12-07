"""Tests for the voice embedding service client."""

import httpx
import pytest

from dna.transcription_providers.whisperlive.embedding import (
    SpeakerEmbedder,
    speaker_embedding_url,
)


def _embedder(handler) -> SpeakerEmbedder:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SpeakerEmbedder("http://embed:9100/", client=client)


class TestSpeakerEmbedder:
    async def test_posts_the_audio_and_returns_the_embedding(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["body"] = request.content
            return httpx.Response(200, json={"embedding": [0.6, 0.8]})

        embedder = _embedder(handler)
        assert await embedder.embed(b"\x00" * 8) == [0.6, 0.8]
        assert seen == {"url": "http://embed:9100/embed", "body": b"\x00" * 8}

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(422, json={"detail": "Audio is too short to embed."}),
            httpx.Response(200, json={"embedding": []}),
            httpx.Response(200, json={"nope": 1}),
            httpx.Response(200, text="not json"),
        ],
    )
    async def test_unusable_answers_are_none(self, response):
        embedder = _embedder(lambda request: response)
        assert await embedder.embed(b"\x00" * 8) is None

    async def test_a_connection_failure_is_none_not_an_error(self):
        def handler(request):
            raise httpx.ConnectError("refused")

        embedder = _embedder(handler)
        assert await embedder.embed(b"\x00" * 8) is None
        assert await embedder.available() is False

    async def test_available_follows_the_health_check(self):
        up = _embedder(lambda request: httpx.Response(200, json={"status": "ok"}))
        down = _embedder(lambda request: httpx.Response(503))
        assert await up.available() is True
        assert await down.available() is False


class TestSpeakerEmbeddingUrl:
    def test_defaults_to_the_bundled_service(self, monkeypatch):
        monkeypatch.delenv("SPEAKER_EMBEDDING_URL", raising=False)
        assert speaker_embedding_url() == "http://speaker-embedding:9100"

    def test_can_point_elsewhere_or_be_turned_off(self, monkeypatch):
        monkeypatch.setenv("SPEAKER_EMBEDDING_URL", "http://gpu-box:9100/")
        assert speaker_embedding_url() == "http://gpu-box:9100"
        for value in ("", "off", "none"):
            monkeypatch.setenv("SPEAKER_EMBEDDING_URL", value)
            assert speaker_embedding_url() is None
