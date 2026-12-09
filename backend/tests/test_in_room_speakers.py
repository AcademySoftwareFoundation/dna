"""Tests for DNA's own in-room speaker grouping."""

import numpy as np
import pytest

from dna.transcription_providers.whisperlive.audio_window import AudioWindow
from dna.transcription_providers.whisperlive.speakers import SpeakerTracker

DIM = 32


def _voice(seed: int) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=DIM)
    return v / np.linalg.norm(v)


def _near(voice: np.ndarray, similarity: float, seed: int) -> np.ndarray:
    """A unit vector at the given cosine similarity to ``voice``."""
    noise = np.random.default_rng(seed).normal(size=DIM)
    noise -= noise.dot(voice) * voice
    noise /= np.linalg.norm(noise)
    return similarity * voice + np.sqrt(1 - similarity**2) * noise


A, B, C = _voice(1), _voice(2), _voice(3)


class TestAdd:
    def test_two_voices_become_two_speakers(self):
        t = SpeakerTracker()
        assert t.add("s1", _near(A, 0.9, 10), 4.0) == "Speaker 1"
        assert t.add("s2", _near(B, 0.9, 11), 4.0) == "Speaker 2"
        assert t.add("s3", _near(A, 0.8, 12), 3.0) == "Speaker 1"
        assert t.add("s4", _near(B, 0.8, 13), 3.0) == "Speaker 2"

    def test_a_short_segment_cannot_start_a_speaker(self):
        t = SpeakerTracker()
        t.add("s1", _near(A, 0.9, 10), 4.0)
        t.add("s2", _near(B, 0.9, 11), 4.0)
        # One second, and unlike either voice: this is what used to become
        # "Speaker 3". It stays unlabelled instead.
        assert t.add("s3", C, 1.0) == "Speaker"
        assert t.speaker_count == 2

    def test_a_short_segment_joins_its_nearest_speaker_on_a_weaker_match(self):
        t = SpeakerTracker()
        t.add("s1", A, 4.0)
        t.add("s2", B, 4.0)
        # 0.35 is below the 0.45 a long segment needs.
        assert t.add("s3", _near(A, 0.35, 12), 1.0) == "Speaker 1"

    def test_short_segments_do_not_move_the_centroid(self):
        t = SpeakerTracker()
        t.add("s1", A, 4.0)
        for i in range(20):
            t.add(f"short{i}", _near(A, 0.5, 100 + i), 1.0)
        assert float(np.dot(t._centroids[1], A)) == pytest.approx(1.0)

    def test_a_segment_without_an_embedding_takes_the_previous_speaker(self):
        t = SpeakerTracker()
        assert t.add("s0", None, 0.3) == "Speaker"
        t.add("s1", A, 4.0)
        t.add("s2", B, 4.0)
        assert t.add("s3", None, 0.3) == "Speaker 2"

    def test_a_first_short_segment_waits_for_someone_to_compare_with(self):
        t = SpeakerTracker()
        assert t.add("s1", _near(A, 0.8, 10), 1.0) == "Speaker"
        assert t.add("s2", A, 4.0) == "Speaker 1"
        assert t.refine() == {"s1": "Speaker 1"}

    def test_the_speaker_count_caps_new_speakers(self):
        t = SpeakerTracker(max_speakers=2)
        t.add("s1", A, 4.0)
        t.add("s2", B, 4.0)
        # A third voice, long enough to found a speaker, but the room has two
        # people: it goes to the closer one.
        label = t.add("s3", _near(A, 0.2, 12), 4.0)
        assert label == "Speaker 1"
        assert t.speaker_count == 2

    def test_bad_embeddings_are_treated_as_missing(self):
        t = SpeakerTracker()
        t.add("s1", A, 4.0)
        assert t.add("s2", [0.0] * DIM, 4.0) == "Speaker 1"
        assert t.add("s3", [float("nan")] * DIM, 4.0) == "Speaker 1"
        assert t.add("s4", [], 4.0) == "Speaker 1"


class TestRefine:
    def test_one_person_split_in_two_is_merged(self):
        t = SpeakerTracker()
        # Two unlike takes of the same voice found two speakers...
        t.add("s1", _near(A, 0.62, 10), 2.5)
        assert t.add("s2", _near(A, 0.62, 11), 2.5) == "Speaker 2"
        # ...and more speech shows both sit close to one voice.
        for i in range(4):
            t.add(f"a{i}", _near(A, 0.95, 20 + i), 5.0)
        changes = t.refine()
        assert t.speaker_count == 1
        assert set(t.labels().values()) == {next(iter(changes.values()))}

    def test_merging_keeps_the_speaker_heard_most(self):
        t = SpeakerTracker()
        t.add("s1", _near(A, 0.62, 10), 2.5)  # Speaker 1, little speech
        t.add("s2", _near(A, 0.62, 11), 6.0)  # Speaker 2, more speech
        t.add("s3", A, 6.0)
        t.refine()
        assert t.speaker_count == 1
        kept = set(t.labels().values())
        assert kept == {t.add("s4", A, 4.0)}

    def test_distinct_voices_are_left_apart(self):
        t = SpeakerTracker()
        for i in range(3):
            t.add(f"a{i}", _near(A, 0.9, 10 + i), 4.0)
            t.add(f"b{i}", _near(B, 0.9, 20 + i), 4.0)
        assert t.refine() == {}
        assert t.speaker_count == 2

    def test_a_stray_speaker_is_folded_into_a_near_neighbour(self):
        t = SpeakerTracker()
        for i in range(3):
            t.add(f"a{i}", _near(A, 0.95, 10 + i), 4.0)
        # Long enough to found a speaker, heard once, and not far from A.
        assert t.add("odd", _near(A, 0.38, 30), 2.2) == "Speaker 2"
        assert t.refine() == {"odd": "Speaker 1"}

    def test_a_brief_but_distinct_speaker_is_kept(self):
        t = SpeakerTracker()
        for i in range(3):
            t.add(f"a{i}", _near(A, 0.95, 10 + i), 4.0)
        t.add("b", B, 2.2)
        assert t.refine() == {}
        assert t.speaker_count == 2

    def test_an_early_wrong_guess_is_moved(self):
        t = SpeakerTracker()
        t.add("a1", _near(A, 0.5, 10), 4.0)
        # Sits between the two first impressions and lands on Speaker 1...
        between = _near(B, 0.75, 40)
        t.add("b1", _near(B, 0.9, 20), 4.0)
        t.add("x", between, 2.0)
        t._entries["x"].speaker = 1
        for i in range(3):
            t.add(f"b{i + 2}", _near(B, 0.95, 21 + i), 4.0)
        # ...but with B's voice established it clearly belongs there.
        assert t.refine().get("x") == "Speaker 2"

    def test_the_cap_merges_the_closest_speakers(self):
        t = SpeakerTracker()
        t.add("a", A, 4.0)
        t.add("b", B, 4.0)
        t.add("a2", _near(A, 0.4, 12), 4.0)  # a third speaker, nearest to A
        assert t.speaker_count == 3
        t.max_speakers = 2
        changes = t.refine()
        assert t.speaker_count == 2
        assert changes == {"a2": "Speaker 1"}

    def test_numbers_are_not_reused_after_a_merge(self):
        t = SpeakerTracker()
        t.add("s1", _near(A, 0.62, 10), 2.5)
        t.add("s2", _near(A, 0.62, 11), 2.5)
        for i in range(3):
            t.add(f"a{i}", A, 5.0)
        t.refine()
        assert t.add("b", B, 4.0) == "Speaker 3"

    def test_refine_with_nothing_heard_is_a_no_op(self):
        assert SpeakerTracker().refine() == {}

    def test_a_custom_threshold_is_used(self):
        loose, strict = SpeakerTracker(threshold=0.3), SpeakerTracker(threshold=0.7)
        for t in (loose, strict):
            t.add("s1", A, 4.0)
        take = _near(A, 0.5, 10)
        assert loose.add("s2", take, 4.0) == "Speaker 1"
        assert strict.add("s2", take, 4.0) == "Speaker 2"


class TestAudioWindow:
    @staticmethod
    def _pcm(seconds: float, value: float) -> bytes:
        return np.full(int(seconds * 16000), value, dtype="<f4").tobytes()

    def test_slices_by_time_across_chunks(self):
        w = AudioWindow()
        w.append(self._pcm(1, 0.1))
        w.append(self._pcm(1, 0.2))
        w.append(self._pcm(1, 0.3))
        got = np.frombuffer(w.slice(0.5, 2.5), dtype="<f4")
        assert got.size == 32000
        assert got[0] == pytest.approx(0.1) and got[-1] == pytest.approx(0.3)
        assert np.count_nonzero(np.isclose(got, 0.2)) == 16000

    def test_old_audio_is_dropped(self):
        w = AudioWindow(max_seconds=2)
        for value in (0.1, 0.2, 0.3, 0.4):
            w.append(self._pcm(1, value))
        assert w.slice(0, 1) == b""
        tail = np.frombuffer(w.slice(1.5, 4), dtype="<f4")
        assert tail.size == 32000 and tail[0] == pytest.approx(0.3)

    def test_ranges_outside_the_audio_are_empty_or_clamped(self):
        w = AudioWindow()
        w.append(self._pcm(1, 0.1))
        assert w.slice(2, 3) == b""
        assert w.slice(0.5, 0.5) == b""
        assert len(w.slice(0.5, 9)) == 8000 * 4

    def test_torn_chunks_are_trimmed_to_whole_samples(self):
        w = AudioWindow()
        w.append(b"\x00" * 10)
        assert len(w.slice(0, 1)) == 8
