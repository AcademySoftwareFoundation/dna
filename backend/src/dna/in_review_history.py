"""When each version came into review, so speech is filed by when it was said.

A transcript line reaches DNA some seconds after it was spoken: a transcriber
holds a line until the speaker pauses. By then the review may have moved on,
so a line cannot be filed under whatever is in review when it arrives. The
session keeps the times of its last in-review changes, and a line goes to the
version that was in review for most of the time it was being spoken.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from dna.models.session import InReviewChange, Session

# Lines arrive seconds late, not minutes: a few changes back is plenty, even
# when someone skips quickly through a playlist.
MAX_CHANGES = 20

Pair = tuple[Optional[str], Optional[str]]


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
