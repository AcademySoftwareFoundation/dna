"""Tests for mapping a sender's clock onto a recording's timeline."""

from datetime import datetime, timedelta, timezone

import pytest

from dna.models.recording_session import ClockAnchor, ClockMapping
from dna.recording.clock import as_utc, epoch_seconds, to_session_time


def mapping(*pairs: tuple[float, float]) -> ClockMapping:
    return ClockMapping(
        anchors=[ClockAnchor(source_time=s, session_time=t) for s, t in pairs]
    )


class TestToSessionTime:
    def test_single_anchor_is_an_offset(self):
        clock = mapping((1000.0, 0.0))
        assert to_session_time(clock, 1000.0) == 0.0
        assert to_session_time(clock, 1012.5) == 12.5
        assert to_session_time(clock, 998.0) == -2.0

    def test_anchor_need_not_be_at_session_start(self):
        clock = mapping((500.0, 30.0))
        assert to_session_time(clock, 510.0) == 40.0

    def test_interpolates_between_anchors_to_absorb_drift(self):
        # The sender's clock ran 1% fast over 100 seconds of session time.
        clock = mapping((0.0, 0.0), (101.0, 100.0))
        assert to_session_time(clock, 50.5) == pytest.approx(50.0)

    def test_uses_the_pair_that_brackets_the_time(self):
        clock = mapping((0.0, 0.0), (10.0, 10.0), (20.0, 30.0))
        assert to_session_time(clock, 5.0) == pytest.approx(5.0)
        assert to_session_time(clock, 15.0) == pytest.approx(20.0)

    def test_runs_at_unit_rate_outside_the_anchors(self):
        clock = mapping((0.0, 0.0), (101.0, 100.0))
        assert to_session_time(clock, -4.0) == -4.0
        assert to_session_time(clock, 111.0) == 110.0

    def test_no_anchors_is_an_error(self):
        with pytest.raises(ValueError):
            to_session_time(ClockMapping(anchors=[]), 1.0)


class TestUtcHelpers:
    def test_naive_datetimes_are_taken_as_utc(self):
        naive = datetime(2026, 10, 14, 17, 0, 0)
        assert as_utc(naive) == datetime(2026, 10, 14, 17, 0, 0, tzinfo=timezone.utc)

    def test_aware_datetimes_are_converted(self):
        eastern = timezone(timedelta(hours=-4))
        local = datetime(2026, 10, 14, 13, 0, 0, tzinfo=eastern)
        assert as_utc(local) == datetime(2026, 10, 14, 17, 0, 0, tzinfo=timezone.utc)
        assert epoch_seconds(local) == epoch_seconds(datetime(2026, 10, 14, 17, 0, 0))
