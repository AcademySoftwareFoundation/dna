"""Transcript lines are filed by when they were spoken, not when they arrive."""

from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

from dna.in_review_history import (
    MAX_CHANGES,
    changed_history,
    in_review_during,
    split_by_in_review,
)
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


TWO_SHOTS = (
    "This one is looking solid. Move forward in this direction. "
    "Okay, so the pink guy. This is great. I like the material here."
)


class TestSplitting:
    def _split(self, start, end, text=TWO_SHOTS, history=None, **extra):
        segment = {**_segment("u:1", start, end, text), **extra}
        parts = split_by_in_review(session("B", history or A_THEN_B), segment)
        return segment, parts

    def test_a_line_across_a_change_is_cut_at_the_nearest_sentence_end(self):
        # The change is 45% of the way through; the sentence ends at 48%.
        segment, parts = self._split(12, 52, start_time=100.0, end_time=140.0)
        (first_pair, first), (second_pair, second) = parts
        assert (first_pair, second_pair) == (("45", "A"), ("45", "B"))
        assert first["text"] == (
            "This one is looking solid. Move forward in this direction."
        )
        assert second["text"] == (
            "Okay, so the pink guy. This is great. I like the material here."
        )
        assert (first["segment_id"], second["segment_id"]) == ("u:1", "u:1~1")
        assert first["absolute_start_time"] == segment["absolute_start_time"]
        assert first["absolute_end_time"] == second["absolute_start_time"] == iso(30)
        assert second["absolute_end_time"] == segment["absolute_end_time"]
        assert (first["start_time"], first["end_time"]) == (100.0, 118.0)
        assert (second["start_time"], second["end_time"]) == (118.0, 140.0)
        assert segment["text"] == TWO_SHOTS  # the segment given is left alone

    def test_without_a_sentence_end_nearby_it_is_cut_between_words(self):
        text = "one two three four five six seven eight nine ten"
        _, parts = self._split(20, 40, text)
        assert [part["text"] for _, part in parts] == [
            "one two three four five",
            "six seven eight nine ten",
        ]

    def test_a_line_that_only_just_crosses_a_change_stays_whole(self):
        segment, parts = self._split(29, 52)
        assert parts == [(("45", "B"), segment)]
        assert parts[0][1] is segment
        segment, parts = self._split(5, 33)
        assert parts == [(("45", "A"), segment)]

    def test_a_line_within_one_version_stays_whole(self):
        segment, parts = self._split(31, 60)
        assert parts == [(("45", "B"), segment)]

    def test_a_line_across_several_changes_gets_a_part_for_each(self):
        history = [change("A", None), change("B", at(30)), change("C", at(50))]
        text = "First shot notes here. Second shot notes here. Third shot notes here."
        _, parts = self._split(10, 70, text, history)
        assert [(pair[1], part["text"]) for pair, part in parts] == [
            ("A", "First shot notes here."),
            ("B", "Second shot notes here."),
            ("C", "Third shot notes here."),
        ]
        assert [part["segment_id"] for _, part in parts] == ["u:1", "u:1~1", "u:1~2"]

    def test_a_version_skipped_past_gets_no_part(self):
        history = [
            change("A", None),
            change("skipped", at(30)),
            change("B", at(31)),
        ]
        _, parts = self._split(12, 52, history=history)
        assert [pair[1] for pair, _ in parts] == ["A", "B"]
        # Flicking away and straight back is no change at all.
        history = [change("A", None), change("B", at(30)), change("A", at(31))]
        segment, parts = self._split(12, 52, history=history)
        assert [part for _, part in parts] == [segment]

    def test_what_cannot_be_split_stays_whole(self):
        for start, end, text in (
            (12, 52, "oneword"),
            (12, 16, TWO_SHOTS),  # too short to have two parts
            (12, 12, TWO_SHOTS),
        ):
            segment, parts = self._split(start, end, text)
            assert [part for _, part in parts] == [segment]
        segment = _segment("u:1", 12, 52, TWO_SHOTS)
        assert split_by_in_review(session("B"), segment)[0][1] is segment
        segment["absolute_end_time"] = "garbled"
        assert split_by_in_review(session("B", A_THEN_B), segment)[0][1] is segment

    def test_a_time_with_nothing_in_review_counts_as_the_current_version(self):
        history = [change("A", None), change(None, at(30)), change("B", at(60))]
        _, parts = self._split(12, 52, history=history)
        assert [pair for pair, _ in parts] == [("45", "A"), ("45", "B")]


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

    async def test_a_line_across_a_change_is_stored_as_a_part_under_each_version(
        self, service
    ):
        stored = await _store(
            service, session("B", A_THEN_B), [_segment("u:1", 12, 52, TWO_SHOTS)]
        )
        assert stored == 2
        calls = service.storage_provider.upsert_segment.call_args_list
        assert [
            (c.kwargs["version_id"], c.kwargs["segment_id"], c.kwargs["data"].text)
            for c in calls
        ] == [
            ("A", "u:1", "This one is looking solid. Move forward in this direction."),
            (
                "B",
                "u:1~1",
                "Okay, so the pink guy. This is great. I like the material here.",
            ),
        ]
        envelopes = {
            call.args[0]["version_id"]: call.args[0]["confirmed"]
            for call in service.event_publisher.ws_manager.broadcast.call_args_list
        }
        assert [seg["segment_id"] for seg in envelopes["A"]] == ["u:1"]
        assert [seg["segment_id"] for seg in envelopes["B"]] == ["u:1~1"]

    async def test_segments_that_cannot_be_stored_are_still_broadcast(self, service):
        nameless = {"text": "no id", "absolute_start_time": iso(2)}
        await _store(service, session("B", A_THEN_B), [nameless])
        service.storage_provider.upsert_segment.assert_not_called()
        envelope = service.event_publisher.ws_manager.broadcast.call_args.args[0]
        assert envelope["confirmed"] == [nameless]
