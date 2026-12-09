"""Map WhisperLive result messages onto DNA's confirmed/pending frame shape."""

from datetime import datetime, timedelta, timezone
from typing import Any

from dna.transcription_providers.transcription_provider_base import UNKNOWN_SPEAKER

# Speaker label for in-room audio whose speaker is not known: all of it when
# speaker detection is off, and in-progress text when it is on (WhisperLive
# only labels a segment once it is complete). It cannot be null: the
# transcript renderer keys live (pending) text by the frame's speaker and
# drops text that has none.
IN_ROOM_SPEAKER = UNKNOWN_SPEAKER


class SpeakerLabeler:
    """Names the voices WhisperLive tells apart "Speaker 1", "Speaker 2", ...

    WhisperLive numbers voices per connection and forgets them when the
    connection ends, so its "SPEAKER_00" after a reconnect may be a different
    person. Labels are therefore keyed by connection and numbering carries on
    across connections: a voice heard after a reconnect gets a new number
    rather than being merged into an earlier one by mistake.

    One labeler belongs to one recording. It holds labels only, never audio or
    voice data.
    """

    def __init__(self) -> None:
        self._labels: dict[tuple[str, str], str] = {}

    def label(self, connection: str, raw: str) -> str:
        key = (connection, raw)
        if key not in self._labels:
            self._labels[key] = f"{IN_ROOM_SPEAKER} {len(self._labels) + 1}"
        return self._labels[key]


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

    With a ``labeler``, completed segments carry the speaker WhisperLive
    detected. A completed segment it could not label (too short to tell)
    takes the previous segment's speaker, since a short interjection usually
    comes mid-turn.
    """

    def __init__(
        self,
        uid: str,
        started_at: datetime,
        labeler: SpeakerLabeler | None = None,
    ) -> None:
        self.uid = uid
        self.started_at = started_at
        self.language: str | None = None
        self._labeler = labeler
        self._last_speaker = IN_ROOM_SPEAKER
        self._emitted: dict[str, tuple[str, str]] = {}
        self._pending: list[dict[str, Any]] = []
        self._last_pending_text: str | None = None

    def _speaker(self, raw: Any) -> str:
        if self._labeler is None:
            return IN_ROOM_SPEAKER
        if isinstance(raw, str) and raw.strip():
            self._last_speaker = self._labeler.label(self.uid, raw.strip())
        return self._last_speaker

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
                segment_id = segment["segment_id"]
                emitted = self._emitted.get(segment_id)
                if emitted is not None and emitted[0] == text:
                    continue
                # A reworded segment keeps the speaker it was first given.
                speaker = emitted[1] if emitted else self._speaker(raw.get("speaker"))
                self._emitted[segment_id] = (text, speaker)
                confirmed.append({**segment, "speaker": speaker, "completed": True})
            else:
                pending.append(segment)

        pending_text = "\n".join(seg["text"] for seg in pending)
        if not confirmed and pending_text == self._last_pending_text:
            return None
        self._pending = pending
        self._last_pending_text = pending_text
        return confirmed, pending

    def assign_speaker(self, segment_id: str, speaker: str) -> None:
        """Record a speaker decided outside the mapper for an emitted segment.

        A later rewording of the segment then keeps that speaker.
        """
        emitted = self._emitted.get(segment_id)
        if emitted is not None:
            self._emitted[segment_id] = (emitted[0], speaker)

    def flush(self) -> list[dict[str, Any]]:
        """Promote whatever is still in progress to confirmed.

        Called when the connection ends, so the last sentence spoken before
        Stop (or before a reconnect) is kept rather than discarded as a draft.
        """
        # Unfinished text was never labelled and keeps the generic speaker:
        # guessing the previous speaker is wrong whenever the turn changed.
        promoted = [
            {**seg, "completed": True}
            for seg in self._pending
            if seg["segment_id"] not in self._emitted
            or self._emitted[seg["segment_id"]][0] != seg["text"]
        ]
        for seg in promoted:
            self._emitted[seg["segment_id"]] = (seg["text"], seg["speaker"])
        self._pending = []
        self._last_pending_text = ""
        return promoted
