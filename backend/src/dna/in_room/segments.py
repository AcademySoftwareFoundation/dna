"""Map WhisperLive result messages onto DNA's confirmed/pending frame shape."""

from datetime import datetime, timedelta, timezone
from typing import Any

# Speaker label for in-room audio until speaker detection exists. It cannot be
# null: the transcript renderer keys live (pending) text by speaker and drops
# text that has none.
IN_ROOM_SPEAKER = "Speaker"


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _seconds(value: Any) -> float | None:
    # WhisperLive sends start/end as strings with three decimals.
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class SegmentMapper:
    """Turns one WhisperLive connection's messages into DNA transcript frames.

    WhisperLive resends a rolling window of its last few segments in every
    message, completed ones included. This keeps track of what has already been
    emitted so each completed segment is stored once (and again only if its
    text changes), and remembers the in-progress segment so it can be kept when
    the stream ends before WhisperLive finalises it.

    One mapper belongs to one WhisperLive connection: segment times are offsets
    from the start of that connection's audio, and ``uid`` namespaces the ids.
    """

    def __init__(self, uid: str, started_at: datetime) -> None:
        self.uid = uid
        self.started_at = started_at
        self.language: str | None = None
        self._emitted: dict[str, str] = {}
        self._pending: list[dict[str, Any]] = []
        self._last_pending_text: str | None = None

    def _segment(self, start: float, end: float, text: str) -> dict[str, Any]:
        return {
            # Keyed by start time, not position in the window: indices shift as
            # older segments drop off, a start offset does not.
            "segment_id": f"{self.uid}:{round(start * 1000)}",
            "text": text,
            "speaker": IN_ROOM_SPEAKER,
            "language": self.language,
            "start_time": start,
            "end_time": end,
            "absolute_start_time": _iso(self.started_at + timedelta(seconds=start)),
            "absolute_end_time": _iso(self.started_at + timedelta(seconds=end)),
            "updated_at": _iso(datetime.now(timezone.utc)),
        }

    def map(
        self, segments: list[Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
        """Return ``(confirmed, pending)`` for a result message.

        ``confirmed`` holds only segments not emitted before. Returns ``None``
        when the message changes nothing, so idle repeats are not broadcast.
        """
        confirmed: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for raw in segments:
            if not isinstance(raw, dict):
                continue
            text = str(raw.get("text") or "").strip()
            start = _seconds(raw.get("start"))
            if not text or start is None:
                continue
            end = _seconds(raw.get("end"))
            segment = self._segment(start, end if end is not None else start, text)
            # Only an explicit `completed` is final. Earlier segments in the
            # window can still be rewritten, and storing one would freeze a
            # partial phrase.
            if raw.get("completed") is True:
                if self._emitted.get(segment["segment_id"]) == text:
                    continue
                self._emitted[segment["segment_id"]] = text
                confirmed.append({**segment, "completed": True})
            else:
                pending.append(segment)

        pending_text = "\n".join(seg["text"] for seg in pending)
        if not confirmed and pending_text == self._last_pending_text:
            return None
        self._pending = pending
        self._last_pending_text = pending_text
        return confirmed, pending

    def flush(self) -> list[dict[str, Any]]:
        """Promote whatever is still in progress to confirmed.

        Called when the connection ends, so the last sentence spoken before
        Stop (or before a reconnect) is kept rather than discarded as a draft.
        """
        promoted = [
            {**seg, "completed": True}
            for seg in self._pending
            if self._emitted.get(seg["segment_id"]) != seg["text"]
        ]
        for seg in promoted:
            self._emitted[seg["segment_id"]] = seg["text"]
        self._pending = []
        self._last_pending_text = ""
        return promoted
