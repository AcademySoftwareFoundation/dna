"""Working out which stretch of a recording belongs to which version.

A span is the time one version was in review: from the change that brought it
in to the next change, or to the end of the recording. Pure functions only;
the cutting itself is in ``dna.recording.segmenter``.
"""

from dataclasses import dataclass
from itertools import zip_longest
from typing import Optional

from dna.models.recording_session import InReviewEvent

# Spans shorter than this are not worth a clip: they are what stepping past a
# version on the way to another looks like.
DEFAULT_MIN_SPAN_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class Span:
    """One visit to a version, on the session timeline."""

    playlist_id: Optional[str]
    version_id: str
    start: float
    end: float
    # 1 for the first visit to this version in the recording, 2 for the next.
    clip_index: int

    @property
    def duration(self) -> float:
        return self.end - self.start


def compute_spans(
    events: list[InReviewEvent],
    duration: float,
    min_seconds: float = DEFAULT_MIN_SPAN_SECONDS,
) -> list[Span]:
    """The spans of a recording ``duration`` seconds long, in time order.

    - Time before the first event, and time when nothing was in review,
      belongs to no version and produces no span.
    - Events are ordered by their session time, not their arrival: a sender
      on its own clock may deliver them late or out of order.
    - A span shorter than ``min_seconds`` is dropped. When that leaves two
      visits to the same version back to back, they become one span that
      includes the moment in between: the reviewer never really left.
    - A version visited again later gets a span of its own, with the next
      ``clip_index``.
    """
    ordered = sorted(
        (e for e in events if e.session_time < duration),
        key=lambda e: max(e.session_time, 0.0),
    )

    # (playlist_id, version_id, start, end) for every stretch with a version.
    raw: list[tuple[Optional[str], str, float, float]] = []
    for event, following in zip_longest(ordered, ordered[1:]):
        if event.version_id is None:
            continue
        start = max(event.session_time, 0.0)
        end = duration if following is None else max(following.session_time, 0.0)
        raw.append((event.playlist_id, event.version_id, start, end))

    merged: list[tuple[Optional[str], str, float, float]] = []
    for playlist_id, version_id, start, end in raw:
        if end - start < min_seconds:
            continue
        previous = merged[-1] if merged else None
        # Only short, dropped spans can lie between two kept ones that are
        # less than min_seconds apart.
        if (
            previous is not None
            and previous[:2] == (playlist_id, version_id)
            and start - previous[3] < min_seconds
        ):
            merged[-1] = (playlist_id, version_id, previous[2], end)
        else:
            merged.append((playlist_id, version_id, start, end))

    visits: dict[tuple[Optional[str], str], int] = {}
    spans: list[Span] = []
    for playlist_id, version_id, start, end in merged:
        key = (playlist_id, version_id)
        visits[key] = visits.get(key, 0) + 1
        spans.append(
            Span(
                playlist_id=playlist_id,
                version_id=version_id,
                start=start,
                end=end,
                clip_index=visits[key],
            )
        )
    return spans
