"""When each version came into review, so speech is filed by when it was said.

A transcript line reaches DNA some seconds after it was spoken: a transcriber
holds a line until the speaker pauses. By then the review may have moved on,
so a line cannot be filed under whatever is in review when it arrives. The
session keeps the times of its last in-review changes, and a line goes to the
version that was in review for most of the time it was being spoken.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from dna.models.session import InReviewChange, Session

# Lines arrive seconds late, not minutes: a few changes back is plenty, even
# when someone skips quickly through a playlist.
MAX_CHANGES = 20

# A segment spoken across a change is only cut when each side is at least
# this long: one that merely starts a moment before a change stays whole.
MIN_PART_SECONDS = 5.0
# How far from where the time says to cut, as a share of the text, a sentence
# end may be and still be taken as the place to cut.
SENTENCE_REACH = 0.2

Pair = tuple[Optional[str], Optional[str]]

_SENTENCE_END = re.compile(r"[.!?\u2026][\"')\]]*\s+")
_WORD_GAP = re.compile(r"\s+")


def changed_history(
    existing: Session, fields: dict[str, Any], now: Optional[datetime] = None
) -> Optional[list[dict[str, Any]]]:
    """The history to store when ``fields`` are applied to ``existing``.

    None when the version in review stays the same (a pin change, or the
    same version set again), so there is nothing to record.
    """
    before: Pair = (existing.in_review_playlist_id, existing.in_review_version_id)
    after: Pair = (
        fields.get("in_review_playlist_id", before[0]),
        fields.get("in_review_version_id", before[1]),
    )
    if after == before:
        return None
    history = [change.model_dump() for change in _changes(existing)]
    if not history and before[1]:
        # What was in review until now, since before anyone kept track.
        history.append(
            InReviewChange(
                playlist_id=before[0], version_id=before[1], since=None
            ).model_dump()
        )
    history.append(
        InReviewChange(
            playlist_id=after[0],
            version_id=after[1],
            since=now or datetime.now(timezone.utc),
        ).model_dump()
    )
    return history[-MAX_CHANGES:]


def _changes(session: Session) -> list[InReviewChange]:
    """The session's recorded changes, however the session was built."""
    history = getattr(session, "in_review_history", None)
    if not isinstance(history, list):
        return []
    return [
        (
            change
            if isinstance(change, InReviewChange)
            else InReviewChange.model_validate(change)
        )
        for change in history
    ]


def _parse(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value:
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def in_review_during(session: Session, start: Any, end: Any = None) -> Pair:
    """The (playlist, version) in review while ``start`` to ``end`` was spoken.

    The version in review for the longest part of that time; for a single
    moment, the one in review then. Falls back to what is in review now when
    the times cannot be read, nothing was recorded, or nothing was in review
    at the time.
    """
    current: Pair = (session.in_review_playlist_id, session.in_review_version_id)
    history = _changes(session)
    began = _parse(start)
    if not history or began is None:
        return current
    ended = _parse(end)
    if ended is None or ended < began:
        ended = began

    best: Optional[InReviewChange] = None
    best_overlap = -1.0
    for index, change in enumerate(history):
        # The oldest change known stands for everything before it too.
        since = _parse(change.since) if index else None
        following = history[index + 1] if index + 1 < len(history) else None
        until = _parse(following.since) if following else None
        if ended > began:
            overlap = (
                min(ended, until or ended) - max(began, since or began)
            ).total_seconds()
        else:
            inside = (since is None or since <= began) and (
                until is None or began < until
            )
            overlap = 0.0 if inside else -1.0
        # A later change wins a tie.
        if overlap >= 0 and overlap >= best_overlap:
            best, best_overlap = change, overlap
    if best is None or not best.version_id or not best.playlist_id:
        return current
    return best.playlist_id, best.version_id


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _cut_index(text: str, share: float, after: int) -> Optional[int]:
    """Where to cut ``text`` for a change ``share`` of the way through it.

    The sentence end nearest that point if one is close, else the nearest
    gap between words. None when there is nowhere to cut past ``after``.
    """
    target = share * len(text)
    for pattern, reach in (
        (_SENTENCE_END, SENTENCE_REACH * len(text)),
        (_WORD_GAP, float(len(text))),
    ):
        places = [
            match.end()
            for match in pattern.finditer(text)
            if after < match.end() < len(text)
        ]
        if places:
            nearest = min(places, key=lambda place: abs(place - target))
            if abs(nearest - target) <= reach:
                return nearest
    return None


def split_by_in_review(
    session: Session, segment: dict[str, Any]
) -> list[tuple[Pair, dict[str, Any]]]:
    """A transcript segment as the parts spoken under each version in review.

    Usually one part: the segment itself, with the version from
    ``in_review_during``. A segment spoken across a change of version is cut
    there, into parts with their own text, times and ids (the first keeps the
    segment's id, so it replaces the segment where that is already shown).

    Segments carry no time for each word, so the text is cut where the change
    falls in the segment's duration, at the nearest sentence end. That takes
    the speech to be evenly paced; it is an estimate.
    """
    start, end = segment.get("absolute_start_time"), segment.get("absolute_end_time")
    whole = [(in_review_during(session, start, end), segment)]
    text = str(segment.get("text") or "").strip()
    began, ended = _parse(start), _parse(end)
    history = _changes(session)
    if not history or began is None or ended is None or not text:
        return whole
    duration = (ended - began).total_seconds()
    if duration < 2 * MIN_PART_SECONDS:
        return whole

    # The stretches of the segment by the version in review during each,
    # as (pair, seconds into the segment it starts).
    current: Pair = (session.in_review_playlist_id, session.in_review_version_id)
    stretches: list[tuple[Pair, float]] = [(in_review_during(session, began), 0.0)]
    for change in history[1:]:
        since = _parse(change.since)
        if since is None or not began < since < ended:
            continue
        pair: Pair = (
            (change.playlist_id, change.version_id)
            if change.playlist_id and change.version_id
            else current
        )
        at = (since - began).total_seconds()
        previous_pair, previous_at = stretches[-1]
        if pair == previous_pair:
            continue
        if at - previous_at < MIN_PART_SECONDS and len(stretches) > 1:
            # Too short to be worth a part: passed over on the way.
            stretches[-1] = (pair, previous_at)
            if len(stretches) > 1 and stretches[-2][0] == pair:
                stretches.pop()
        elif at - previous_at < MIN_PART_SECONDS:
            stretches[-1] = (pair, 0.0)
        else:
            stretches.append((pair, at))
    if len(stretches) > 1 and duration - stretches[-1][1] < MIN_PART_SECONDS:
        stretches.pop()
    if len(stretches) < 2:
        return whole

    parts: list[tuple[Pair, dict[str, Any]]] = []
    cut_from, time_from = 0, 0.0
    pair = stretches[0][0]
    for next_pair, at in stretches[1:]:
        cut = _cut_index(text, at / duration, cut_from)
        if cut is None:
            continue
        parts.append((pair, _part(segment, text[cut_from:cut], began, time_from, at)))
        cut_from, time_from, pair = cut, at, next_pair
    if not parts:
        return whole
    parts.append((pair, _part(segment, text[cut_from:], began, time_from, duration)))
    for index, (_, part) in enumerate(parts[1:], start=1):
        part["segment_id"] = f"{segment.get('segment_id')}~{index}"
    return parts


def _part(
    segment: dict[str, Any], text: str, began: datetime, start: float, end: float
) -> dict[str, Any]:
    part = {
        **segment,
        "text": text.strip(),
        "absolute_start_time": _iso(began + timedelta(seconds=start)),
        "absolute_end_time": _iso(began + timedelta(seconds=end)),
    }
    offset = segment.get("start_time")
    if isinstance(offset, (int, float)) and not isinstance(offset, bool):
        part["start_time"] = round(offset + start, 3)
        part["end_time"] = round(offset + end, 3)
    return part
