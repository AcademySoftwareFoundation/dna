"""Map WhisperLiveKit result messages onto DNA's confirmed/pending frame shape.

Every WhisperLiveKit update carries the whole list of ``lines`` so far (one
line is a stretch of speech by one speaker) plus the text it has heard but not
yet committed (``buffer_diarization``: transcribed, speaker not decided;
``buffer_transcription``: still being transcribed).
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from dna.transcription_providers.transcription_provider_base import UNKNOWN_SPEAKER

# ``speaker`` of a line that marks a silence rather than speech.
SILENCE = -2


def parse_offset(value: Any) -> float | None:
    """Seconds from a line's ``start``/``end``.

    The server formats them ``H:MM:SS.cc``; its API doc shows ``H:MM:SS``.
    Plain numbers are accepted too.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    try:
        seconds = 0.0
        for part in value.strip().split(":"):
            seconds = seconds * 60 + float(part)
        return seconds
    except ValueError:
        return None


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class SpeakerLabeler:
    """Names the server's speaker numbers "Speaker 1", "Speaker 2", ...

    The server numbers voices per connection, so after a reconnect its
    speaker 1 may be someone else. Labels are keyed by connection and the
    numbering carries on: a voice heard after a reconnect gets a new number
    rather than being merged into an earlier one by mistake.
    """

    def __init__(self) -> None:
        self._labels: dict[tuple[str, int], str] = {}

    def label(self, connection: str, speaker: int) -> str:
        key = (connection, speaker)
        if key not in self._labels:
            self._labels[key] = f"{UNKNOWN_SPEAKER} {len(self._labels) + 1}"
        return self._labels[key]


class LineMapper:
    """Turns one WhisperLiveKit connection's updates into DNA transcript frames.

    Every line but the last is treated as final. The last line is still being
    added to, so it is shown as in-progress text together with the buffers,
    under the speaker the server currently gives it, and stored once the next
    line (or a silence) follows it, or when the stream ends.

    The server can still change a line DNA has stored, most often its speaker
    once it has heard more. Those come back from ``map`` as ``revised``.

    Segment ids are keyed by a line's start time. If the server moves a
    stored line's start, the line arrives as a new segment and the old one is
    left behind; nothing here can retract it.

    One mapper belongs to one connection: line times are offsets into that
    connection's audio, and ``uid`` namespaces the ids.
    """

    def __init__(
        self,
        uid: str,
        started_at: datetime,
        labeler: SpeakerLabeler | None = None,
        language: str | None = None,
    ) -> None:
        self.uid = uid
        self.started_at = started_at
        self.language = language
        self._labeler = labeler
        self._emitted: dict[str, tuple[str, str]] = {}
        self._pending: dict[str, Any] | None = None
        self._last_pending: tuple[str, str, str] | None = None
        self._last_end = 0.0

    def _speaker(self, raw: Any) -> str:
        if (
            self._labeler is None
            or isinstance(raw, bool)
            or not isinstance(raw, int)
            or raw < 1
        ):
            return UNKNOWN_SPEAKER
        return self._labeler.label(self.uid, raw)

    def _segment(
        self, start: float, end: float, text: str, speaker: str
    ) -> dict[str, Any]:
        return {
            "segment_id": f"{self.uid}:{round(start * 1000)}",
            "text": text,
            "speaker": speaker,
            "language": self.language,
            "start_time": start,
            "end_time": end,
            "absolute_start_time": _iso(self.started_at + timedelta(seconds=start)),
            "absolute_end_time": _iso(self.started_at + timedelta(seconds=end)),
            "updated_at": _iso(datetime.now(timezone.utc)),
        }

    def _line(self, raw: Any) -> dict[str, Any] | None:
        """A speech line as a segment; None for silence or anything unusable."""
        if not isinstance(raw, dict) or raw.get("speaker") == SILENCE:
            return None
        text = str(raw.get("text") or "").strip()
        start = parse_offset(raw.get("start"))
        if not text or start is None:
            return None
        end = parse_offset(raw.get("end"))
        end = end if end is not None and end >= start else start
        language = raw.get("detected_language")
        if isinstance(language, str) and language:
            self.language = language
        return self._segment(start, end, text, self._speaker(raw.get("speaker")))

    def map(
        self, message: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]] | None:
        """Return ``(confirmed, revised, pending)`` for an update.

        ``confirmed`` are lines not stored before, ``revised`` are stored
        lines whose text or speaker changed. Returns ``None`` when the update
        changes nothing, so idle repeats are not broadcast.
        """
        lines = message.get("lines")
        lines = lines if isinstance(lines, list) else []
        confirmed: list[dict[str, Any]] = []
        revised: list[dict[str, Any]] = []
        last: dict[str, Any] | None = None
        for index, raw in enumerate(lines):
            segment = self._line(raw)
            if segment is None:
                continue
            self._last_end = max(self._last_end, segment["end_time"])
            if index == len(lines) - 1:
                last = segment
                break
            segment_id = segment["segment_id"]
            now = (segment["text"], segment["speaker"])
            before = self._emitted.get(segment_id)
            if before == now:
                continue
            self._emitted[segment_id] = now
            (confirmed if before is None else revised).append(
                {**segment, "completed": True}
            )

        buffered = " ".join(
            part.strip()
            for part in (
                message.get("buffer_diarization"),
                message.get("buffer_transcription"),
            )
            if isinstance(part, str) and part.strip()
        )
        pending: list[dict[str, Any]] = []
        self._pending = None
        if last is not None:
            # Kept without the buffered words for ``flush``: the server
            # commits those itself when the audio ends. They are shown under
            # this line's speaker, which is the server's best guess so far.
            self._pending = last
            text = f"{last['text']} {buffered}".strip()
            pending.append({**last, "text": text})
        elif buffered:
            start = self._last_end
            self._pending = self._segment(start, start, buffered, UNKNOWN_SPEAKER)
            pending.append(dict(self._pending))

        shown = (
            (pending[0]["segment_id"], pending[0]["text"], pending[0]["speaker"])
            if pending
            else ("", "", "")
        )
        if not confirmed and not revised and shown == self._last_pending:
            return None
        self._last_pending = shown
        return confirmed, revised, pending

    def flush(self) -> list[dict[str, Any]]:
        """Promote the line in progress to confirmed.

        Called when the connection ends, so the last thing said before Stop
        (or before a reconnect) is kept rather than discarded as a draft.
        """
        segment, self._pending = self._pending, None
        self._last_pending = ("", "", "")
        if segment is None:
            return []
        now = (segment["text"], segment["speaker"])
        if self._emitted.get(segment["segment_id"]) == now:
            return []
        self._emitted[segment["segment_id"]] = now
        return [{**segment, "completed": True}]
