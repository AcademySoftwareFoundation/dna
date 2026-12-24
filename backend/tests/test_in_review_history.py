"""Transcript lines are filed by when they were spoken, not when they arrive."""

from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

from dna.in_review_history import MAX_CHANGES, changed_history, in_review_during
from dna.models.session import InReviewChange, Session
from dna.transcription_service import TranscriptionService

T0 = datetime(2026, 12, 24, 19, 8, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def iso(seconds: float) -> str:
    return at(seconds).isoformat().replace("+00:00", "Z")


def session(version="B", history=None, **extra) -> Session:
    return Session(
        _id="s1",
        project_id="124",
        playlist_ids=["45"],
        in_review_playlist_id="45" if version else None,
        in_review_version_id=version,
        in_review_history=history or [],
        **extra,
    )


def change(version, since, playlist="45"):
    return InReviewChange(
        playlist_id=playlist if version else None, version_id=version, since=since
    )


A_THEN_B = [change("A", None), change("B", at(30))]


class TestChangedHistory:
    def test_first_change_also_records_what_was_in_review_before(self):
        history = changed_history(
            session("A"), {"in_review_version_id": "B"}, now=at(30)
        )
        assert [(c["version_id"], c["since"]) for c in history] == [
            ("A", None),
            ("B", at(30)),
        ]

    def test_nothing_before_the_first_version(self):
        history = changed_history(
            session(None),
            {"in_review_playlist_id": "45", "in_review_version_id": "A"},
            now=at(5),
        )
        assert [(c["playlist_id"], c["version_id"]) for c in history] == [("45", "A")]

    def test_same_version_or_only_a_pin_is_no_change(self):
        existing = session("A")
        assert changed_history(existing, {"in_review_pinned": True}) is None
        assert (
            changed_history(
                existing, {"in_review_playlist_id": "45", "in_review_version_id": "A"}
            )
            is None
        )
        assert changed_history(existing, {}) is None

    def test_clearing_is_a_change_and_the_time_defaults_to_now(self):
        history = changed_history(
            session("B", A_THEN_B),
            {"in_review_playlist_id": None, "in_review_version_id": None},
        )
        assert [c["version_id"] for c in history] == ["A", "B", None]
        assert history[-1]["since"].tzinfo is not None

    def test_only_the_latest_changes_are_kept(self):
        many = [change(f"v{i}", at(i)) for i in range(MAX_CHANGES)]
        history = changed_history(
            session(many[-1].version_id, many),
            {"in_review_version_id": "new"},
            now=at(99),
        )
        assert len(history) == MAX_CHANGES
        assert history[0]["version_id"] == "v1"
        assert history[-1]["version_id"] == "new"


class TestInReviewDuring:
    def test_a_line_spoken_before_the_change_goes_to_the_earlier_version(self):
        assert in_review_during(session("B", A_THEN_B), iso(2), iso(29)) == ("45", "A")

    def test_a_line_spoken_after_the_change_goes_to_the_current_version(self):
        assert in_review_during(session("B", A_THEN_B), iso(31), iso(50)) == ("45", "B")

    def test_a_line_across_the_change_goes_where_most_of_it_was_spoken(self):
        dna_session = session("B", A_THEN_B)
        assert in_review_during(dna_session, iso(29.2), iso(52)) == ("45", "B")
        assert in_review_during(dna_session, iso(10), iso(31)) == ("45", "A")

    def test_a_moment_goes_to_the_version_in_review_then(self):
        dna_session = session("B", A_THEN_B)
        assert in_review_during(dna_session, iso(29)) == ("45", "A")
        assert in_review_during(dna_session, iso(30)) == ("45", "B")
        assert in_review_during(dna_session, iso(40), iso(35)) == ("45", "B")

    def test_several_changes_before_the_line_arrived(self):
        history = [
            change("A", None),
            change("B", at(30)),
            change("C", at(33)),
            change("D", at(36)),
        ]
        dna_session = session("D", history)
        assert in_review_during(dna_session, iso(5), iso(28)) == ("45", "A")
        assert in_review_during(dna_session, iso(33.5), iso(35.5)) == ("45", "C")

    def test_before_the_oldest_change_known_is_that_version(self):
        history = [change("A", at(10)), change("B", at(30))]
        assert in_review_during(session("B", history), iso(1), iso(4)) == ("45", "A")

    def test_times_from_the_database_without_a_zone_are_utc(self):
        history = [change("A", None), change("B", at(30).replace(tzinfo=None))]
        assert in_review_during(session("B", history), iso(2), iso(29)) == ("45", "A")
        assert in_review_during(session("B", history), at(31), at(40)) == ("45", "B")

    def test_falls_back_to_what_is_in_review_now(self):
        current = ("45", "B")
        assert in_review_during(session("B"), iso(2), iso(29)) == current
        assert in_review_during(session("B", A_THEN_B), "garbled", iso(29)) == current
        assert in_review_during(session("B", A_THEN_B), None) == current
        assert in_review_during(session("B", A_THEN_B), 12) == current
        # Nothing was in review while it was spoken.
        cleared = [change("A", None), change(None, at(10)), change("B", at(30))]
        assert in_review_during(session("B", cleared), iso(12), iso(28)) == current
        assert (
            in_review_during(
                mock.Mock(
                    **{"in_review_playlist_id": "45", "in_review_version_id": "B"}
                ),
                iso(2),
                iso(29),
            )
            == current
        )


def _segment(segment_id, start, end, text="words"):
    return {
        "segment_id": segment_id,
        "text": text,
        "absolute_start_time": iso(start),
        "absolute_end_time": iso(end),
    }


@pytest.fixture
def service():
    storage = mock.AsyncMock()
    storage.upsert_segment.return_value = (None, True)
    publisher = mock.Mock()
    publisher.ws_manager.broadcast = mock.AsyncMock()
    svc = TranscriptionService.__new__(TranscriptionService)
    svc.storage_provider = storage
    svc.event_publisher = publisher
    return svc


async def _store(service, dna_session, confirmed, pending=()):
    return await service._store_and_broadcast(
        playlist_id=dna_session.in_review_playlist_id,
        version_id=dna_session.in_review_version_id,
        resumed_at=None,
        speaker="Ada",
        confirmed=list(confirmed),
        pending=list(pending),
        ts="t",
        session_id=dna_session.id,
        in_review=dna_session,
    )


class TestStoring:
    async def test_a_late_line_is_stored_and_broadcast_under_the_earlier_version(
        self, service
    ):
        late = _segment("late", 2, 29)
        now = _segment("now", 31, 34)
        typing = {"text": "still talking"}
        stored = await _store(service, session("B", A_THEN_B), [late, now], [typing])

        assert stored == 2
        filed = {
            call.kwargs["segment_id"]: call.kwargs["version_id"]
            for call in service.storage_provider.upsert_segment.call_args_list
        }
        assert filed == {"late": "A", "now": "B"}

        envelopes = {
            call.args[0]["version_id"]: call.args[0]
            for call in service.event_publisher.ws_manager.broadcast.call_args_list
        }
        assert envelopes["B"]["confirmed"] == [now]
        assert envelopes["B"]["pending"] == [typing]
        assert envelopes["A"]["confirmed"] == [late]
        assert envelopes["A"]["pending"] == []
        assert envelopes["A"]["session_id"] == "s1"

    async def test_without_history_everything_goes_to_the_current_version(
        self, service
    ):
        await _store(service, session("B"), [_segment("x", 2, 29)])
        call = service.storage_provider.upsert_segment.call_args
        assert call.kwargs["version_id"] == "B"
        assert service.event_publisher.ws_manager.broadcast.call_count == 1

    async def test_the_current_envelope_is_sent_even_with_nothing_for_it(self, service):
        await _store(service, session("B", A_THEN_B), [_segment("late", 2, 29)])
        versions = [
            call.args[0]["version_id"]
            for call in service.event_publisher.ws_manager.broadcast.call_args_list
        ]
        assert versions == ["B", "A"]
