"""Client for the voice embedding service used by in-room speaker detection.

The service (``docker/whisperlive/speaker_embed_server.py``) turns a short
piece of audio into an embedding vector. It is optional: when it is not
configured or not reachable, in-room recordings fall back to WhisperLive's
own speaker labels.
"""

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_URL = "http://speaker-embedding:9100"

# Embedding a segment takes well under a second on a CPU. A slow answer must
# not hold up the transcript, so give up quickly and label without it.
EMBED_TIMEOUT_SECONDS = 4.0
HEALTH_TIMEOUT_SECONDS = 2.0


def speaker_embedding_url() -> str | None:
    """Service URL from ``SPEAKER_EMBEDDING_URL``; blank or ``off`` disables it."""
    raw = os.getenv("SPEAKER_EMBEDDING_URL", DEFAULT_URL).strip()
    if not raw or raw.lower() in ("off", "none", "false"):
        return None
    return raw.rstrip("/")


class SpeakerEmbedder:
    """Fetches embeddings over HTTP. Failures return ``None``, never raise."""

    def __init__(self, url: str, client: Any | None = None) -> None:
        self.url = url.rstrip("/")
        self._client = client or httpx.AsyncClient()

    async def available(self) -> bool:
        try:
            response = await self._client.get(
                f"{self.url}/health", timeout=HEALTH_TIMEOUT_SECONDS
            )
            return response.status_code == 200
        except Exception:
            return False

    async def embed(self, pcm: bytes) -> list[float] | None:
        """Embedding for 16 kHz mono float32 PCM, or ``None`` if unavailable."""
        try:
            response = await self._client.post(
                f"{self.url}/embed",
                content=pcm,
                headers={"Content-Type": "application/octet-stream"},
                timeout=EMBED_TIMEOUT_SECONDS,
            )
            if response.status_code != 200:
                return None
            embedding = response.json().get("embedding")
            return embedding if isinstance(embedding, list) and embedding else None
        except Exception as e:
            logger.warning("Speaker embedding request failed: %s", e)
            return None

    async def close(self) -> None:
        try:
            await self._client.aclose()
        except Exception:
            pass
