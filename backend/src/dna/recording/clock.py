"""Mapping a sender's clock onto a recording session's timeline.

DNA does not assume it owns the clock. A review tool that records on its own
machine times its media and its in-review changes on that machine, and tells
DNA how that clock relates to the session with one or more anchors.
"""

from datetime import datetime, timezone
from itertools import pairwise

from dna.models.recording_session import ClockMapping


def as_utc(value: datetime) -> datetime:
    """``value`` as an aware UTC datetime; naive values are taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def epoch_seconds(value: datetime) -> float:
    """``value`` as seconds since the Unix epoch."""
    return as_utc(value).timestamp()


def to_session_time(mapping: ClockMapping, source_time: float) -> float:
    """Where ``source_time`` on a sender's clock falls on the session timeline.

    Between two anchors the result is interpolated, which absorbs drift
    between the clocks. Before the first anchor and after the last, the two
    clocks are taken to run at the same rate.
    """
    anchors = mapping.anchors
    if not anchors:
        raise ValueError("A clock mapping needs at least one anchor")

    first, last = anchors[0], anchors[-1]
    if source_time <= first.source_time:
        return first.session_time + (source_time - first.source_time)
    if source_time >= last.source_time:
        return last.session_time + (source_time - last.source_time)

    # Strictly between the first and last anchors, so one pair brackets it.
    before, after = next(
        (a, b) for a, b in pairwise(anchors) if source_time <= b.source_time
    )
    fraction = (source_time - before.source_time) / (
        after.source_time - before.source_time
    )
    return before.session_time + fraction * (after.session_time - before.session_time)
