"""The most recent audio sent on one transcriber connection, held in memory.

Speaker detection needs the audio of a segment a few seconds after it was
spoken, once the transcriber reports where the segment starts and ends. This
keeps a short rolling window for that purpose only. It is never written
anywhere and is dropped when the connection or the recording ends.
"""

from collections import deque

SAMPLE_RATE = 16000
_BYTES_PER_SAMPLE = 4  # float32

# Long enough to cover a segment that completes late; about 7.7 MB.
DEFAULT_WINDOW_SECONDS = 120.0


class AudioWindow:
    def __init__(self, max_seconds: float = DEFAULT_WINDOW_SECONDS) -> None:
        self._max_samples = int(max_seconds * SAMPLE_RATE)
        self._chunks: deque[tuple[int, bytes]] = deque()
        self._end = 0  # samples appended since the connection started

    def append(self, chunk: bytes) -> None:
        samples = len(chunk) // _BYTES_PER_SAMPLE
        if not samples:
            return
        self._chunks.append((self._end, chunk[: samples * _BYTES_PER_SAMPLE]))
        self._end += samples
        while self._chunks:
            start, oldest = self._chunks[0]
            if start + len(oldest) // _BYTES_PER_SAMPLE > self._end - self._max_samples:
                break
            self._chunks.popleft()

    def slice(self, start_seconds: float, end_seconds: float) -> bytes:
        """PCM between two offsets from the start of the connection.

        Returns whatever part of the range is still held, possibly nothing.
        """
        first = max(0, int(start_seconds * SAMPLE_RATE))
        last = min(self._end, int(end_seconds * SAMPLE_RATE))
        if last <= first:
            return b""
        parts: list[bytes] = []
        for start, chunk in self._chunks:
            end = start + len(chunk) // _BYTES_PER_SAMPLE
            if end <= first:
                continue
            if start >= last:
                break
            lo = max(first, start) - start
            hi = min(last, end) - start
            parts.append(chunk[lo * _BYTES_PER_SAMPLE : hi * _BYTES_PER_SAMPLE])
        return b"".join(parts)
