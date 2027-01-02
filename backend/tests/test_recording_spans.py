"""Tests for working out which stretch of a recording belongs to which version."""

from datetime import datetime, timezone
from itertools import pairwise

from dna.models.recording_session import InReviewEvent
from dna.recording.spans import compute_spans


def event(session_time: float, version_id, playlist_id="45") -> InReviewEvent:
    return InReviewEvent(
        session_time=session_time,
        playlist_id=playlist_id if version_id else None,
        version_id=version_id,
        clock="server",
        source_time=session_time,
        received_at=datetime(2026, 10, 14, tzinfo=timezone.utc),
    )


def bounds(spans):
    return [(s.version_id, s.start, s.end, s.clip_index) for s in spans]


class TestComputeSpans:
    def test_one_span_per_version_ending_at_the_next_change(self):
        events = [event(0, "100"), event(60, "200"), event(150, "300")]

        spans = compute_spans(events, duration=200)

        assert bounds(spans) == [
            ("100", 0, 60, 1),
            ("200", 60, 150, 1),
            ("300", 150, 200, 1),
        ]

    def test_spans_are_contiguous_with_no_gap_or_overlap(self):
        events = [event(0, "100"), event(33.333, "200"), event(71.5, "300")]

        spans = compute_spans(events, duration=100)

        for before, after in pairwise(spans):
            assert before.end == after.start

    def test_time_before_the_first_version_has_no_span(self):
        spans = compute_spans([event(30, "100")], duration=90)

        assert bounds(spans) == [("100", 30, 90, 1)]

    def test_no_events_means_no_spans(self):
        assert compute_spans([], duration=90) == []

    def test_time_with_nothing_in_review_has_no_span(self):
        events = [event(0, "100"), event(40, None), event(70, "200")]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 40, 1), ("200", 70, 100, 1)]

    def test_a_version_reviewed_twice_gets_a_clip_per_visit(self):
        events = [event(0, "100"), event(50, "200"), event(90, "100")]

        spans = compute_spans(events, duration=140)

        assert bounds(spans) == [
            ("100", 0, 50, 1),
            ("200", 50, 90, 1),
            ("100", 90, 140, 2),
        ]

    def test_events_are_ordered_by_time_not_arrival(self):
        events = [event(60, "200"), event(0, "100")]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 60, 1), ("200", 60, 100, 1)]

    def test_events_at_or_after_the_end_are_ignored(self):
        events = [event(0, "100"), event(100, "200"), event(130, "300")]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 100, 1)]

    def test_a_version_stepped_past_gets_no_clip(self):
        events = [event(0, "100"), event(50, "200"), event(50.5, "300")]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 50, 1), ("300", 50.5, 100, 1)]

    def test_stepping_away_and_straight_back_is_one_visit(self):
        events = [event(0, "100"), event(50, "200"), event(51, "100")]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 100, 1)]

    def test_a_real_visit_elsewhere_still_splits_the_version(self):
        events = [event(0, "100"), event(50, "200"), event(53, "100")]

        spans = compute_spans(events, duration=100)

        assert [s.clip_index for s in spans] == [1, 1, 2]

    def test_a_long_run_of_short_visits_does_not_join_two_visits(self):
        events = [
            event(0, "100"),
            event(50, "200"),
            event(51.5, "300"),
            event(53, "100"),
        ]

        spans = compute_spans(events, duration=100)

        assert bounds(spans) == [("100", 0, 50, 1), ("100", 53, 100, 2)]

    def test_min_seconds_is_configurable(self):
        events = [event(0, "100"), event(50, "200"), event(50.5, "300")]

        spans = compute_spans(events, duration=100, min_seconds=0)

        assert [s.version_id for s in spans] == ["100", "200", "300"]

    def test_the_same_version_on_another_playlist_is_counted_separately(self):
        events = [event(0, "100", "45"), event(50, "100", "46")]

        spans = compute_spans(events, duration=100)

        assert [(s.playlist_id, s.clip_index) for s in spans] == [("45", 1), ("46", 1)]

    def test_duration_property(self):
        (span,) = compute_spans([event(10, "100")], duration=25)
        assert span.duration == 15
