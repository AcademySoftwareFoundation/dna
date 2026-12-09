"""Decide which in-room segments were spoken by the same person.

Each completed segment arrives with a voice embedding (a unit vector; two
segments by the same person point in a similar direction). ``SpeakerTracker``
groups them into speakers as they arrive and, unlike a one-pass matcher,
goes back over its earlier decisions as evidence accumulates.

Two failure modes shaped the rules:

* A short segment ("Did you go yesterday?", one second) gives a noisy
  embedding that matches nobody, so a naive matcher invents a new speaker for
  it. Here only a segment long enough to trust may start a speaker, and short
  segments never move a speaker's centroid.
* The first decision about a voice is made on the least evidence. ``refine``
  re-derives the centroids from everything heard so far, merges speakers that
  turned out to be one person, and moves segments that now sit closer to a
  different speaker.

Everything here lives in memory for the length of one recording. Nothing is
written anywhere, and the embeddings are discarded with the tracker.
"""

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from dna.transcription_providers.whisperlive.segments import IN_ROOM_SPEAKER

# Cosine similarity at or above which a segment belongs to a speaker, and two
# speakers' centroids are the same person.
DEFAULT_THRESHOLD = 0.45

# A segment must be at least this long to start a new speaker.
MIN_NEW_SPEAKER_SECONDS = 2.0

# Shorter segments are too noisy to shape a centroid; they are labelled from
# the centroids but do not move them.
MIN_RELIABLE_SECONDS = 1.5

# A short segment has a noisy embedding, so it may join its nearest speaker on
# a weaker match than a long one needs. Below even that it stays unlabelled
# rather than being guessed.
SHORT_SEGMENT_ALLOWANCE = 0.15

# A speaker with less reliable speech than this, heard once, is probably a
# stray rather than a person, and is folded into a near enough neighbour.
STRAY_SPEAKER_SECONDS = 3.0

# A segment already assigned moves to another speaker only if that one is
# closer by this much, so borderline segments do not flip back and forth.
REASSIGN_MARGIN = 0.05

_REFINE_PASSES = 3


@dataclass
class _Entry:
    segment_id: str
    vector: np.ndarray | None
    seconds: float
    speaker: int | None = None

    @property
    def reliable(self) -> bool:
        return self.vector is not None and self.seconds >= MIN_RELIABLE_SECONDS


class SpeakerTracker:
    """Groups one recording's segments into "Speaker 1", "Speaker 2", ...

    ``add`` labels a segment as it completes. ``refine`` revisits every
    earlier label and returns the ones that changed, for the caller to
    correct wherever the segments were stored.

    Speaker numbers are never reused or renumbered: a user may have renamed
    "Speaker 2", and that rename has to keep pointing at the same voice. A
    speaker merged into another simply stops appearing.
    """

    def __init__(
        self,
        threshold: float | None = None,
        max_speakers: int | None = None,
    ) -> None:
        self.threshold = DEFAULT_THRESHOLD if threshold is None else threshold
        self.max_speakers = max_speakers if max_speakers and max_speakers > 0 else None
        self._entries: dict[str, _Entry] = {}
        self._centroids: dict[int, np.ndarray] = {}
        self._next_number = 1
        self._last_speaker: int | None = None

    @staticmethod
    def label(speaker: int | None) -> str:
        return IN_ROOM_SPEAKER if speaker is None else f"{IN_ROOM_SPEAKER} {speaker}"

    def labels(self) -> dict[str, str]:
        return {e.segment_id: self.label(e.speaker) for e in self._entries.values()}

    @property
    def speaker_count(self) -> int:
        return len(self._centroids)

    def add(
        self, segment_id: str, embedding: Sequence[float] | None, seconds: float
    ) -> str:
        """Label a newly completed segment.

        ``embedding`` is ``None`` when the segment could not be embedded (too
        short, or the embedding service failed). It then takes the previous
        segment's speaker, since a brief interjection usually comes mid-turn.
        """
        vector = _unit(embedding)
        entry = _Entry(segment_id, vector, max(0.0, seconds))
        self._entries[segment_id] = entry
        if vector is None:
            entry.speaker = self._last_speaker
            return self.label(entry.speaker)

        entry.speaker = self._choose(entry)
        if entry.speaker is not None:
            self._last_speaker = entry.speaker
            if entry.reliable:
                self._recompute(entry.speaker)
        return self.label(entry.speaker)

    def refine(self) -> dict[str, str]:
        """Revisit every label; return ``{segment_id: label}`` for those changed."""
        before = self.labels()
        for _ in range(_REFINE_PASSES):
            changed = self._merge_same_voices()
            changed |= self._absorb_strays()
            changed |= self._enforce_cap()
            changed |= self._reassign()
            if not changed:
                break
        after = self.labels()
        return {sid: label for sid, label in after.items() if before[sid] != label}

    # ── assignment ───────────────────────────────────────────────────────

    def _nearest(
        self, vector: np.ndarray, exclude: int | None = None
    ) -> tuple[int | None, float]:
        best, best_sim = None, -1.0
        for speaker, centroid in self._centroids.items():
            if speaker == exclude:
                continue
            sim = float(np.dot(vector, centroid))
            if sim > best_sim:
                best, best_sim = speaker, sim
        return best, best_sim

    def _choose(self, entry: _Entry) -> int | None:
        assert entry.vector is not None
        best, sim = self._nearest(entry.vector)
        if best is not None and sim >= self.threshold:
            return best
        full = (
            self.max_speakers is not None and len(self._centroids) >= self.max_speakers
        )
        if entry.seconds >= MIN_NEW_SPEAKER_SECONDS and not full:
            return self._new_speaker(entry.vector)
        if best is None:
            # Nobody to compare with yet and too short to trust: unlabelled
            # until `refine` can place it.
            return None
        if full and entry.seconds >= MIN_NEW_SPEAKER_SECONDS:
            # Everyone the user said is present has been heard, so this is
            # one of them however weak the match.
            return best
        if sim >= self.threshold - SHORT_SEGMENT_ALLOWANCE:
            return best
        return None

    def _new_speaker(self, vector: np.ndarray) -> int:
        speaker = self._next_number
        self._next_number += 1
        self._centroids[speaker] = vector
        return speaker

    # ── centroids ────────────────────────────────────────────────────────

    def _members(self, speaker: int) -> list[_Entry]:
        return [e for e in self._entries.values() if e.speaker == speaker]

    def _reliable_seconds(self, speaker: int) -> float:
        return sum(e.seconds for e in self._members(speaker) if e.reliable)

    def _recompute(self, speaker: int) -> None:
        """Centroid = speech-weighted mean of the speaker's reliable segments."""
        reliable = [e for e in self._members(speaker) if e.reliable]
        if not reliable:
            # Founded on a segment since moved away, or only short ones left:
            # keep the centroid it has so the label remains matchable.
            return
        total = np.sum([e.vector * e.seconds for e in reliable], axis=0)
        norm = float(np.linalg.norm(total))
        if norm > 0:
            self._centroids[speaker] = total / norm

    def _recompute_all(self) -> None:
        for speaker in list(self._centroids):
            self._recompute(speaker)

    def _merge(self, source: int, target: int) -> None:
        for entry in self._members(source):
            entry.speaker = target
        del self._centroids[source]
        if self._last_speaker == source:
            self._last_speaker = target
        self._recompute(target)

    def _keep_and_drop(self, a: int, b: int) -> tuple[int, int]:
        """Of two speakers being merged, keep the one heard more (then first)."""
        seconds_a, seconds_b = self._reliable_seconds(a), self._reliable_seconds(b)
        if seconds_b > seconds_a or (seconds_a == seconds_b and b < a):
            return b, a
        return a, b

    def _closest_pair(self) -> tuple[int, int, float] | None:
        speakers = sorted(self._centroids)
        best: tuple[int, int, float] | None = None
        for i, a in enumerate(speakers):
            for b in speakers[i + 1 :]:
                sim = float(np.dot(self._centroids[a], self._centroids[b]))
                if best is None or sim > best[2]:
                    best = (a, b, sim)
        return best

    # ── refine steps ─────────────────────────────────────────────────────

    def _merge_same_voices(self) -> bool:
        self._recompute_all()
        changed = False
        while (pair := self._closest_pair()) and pair[2] >= self.threshold:
            keep, drop = self._keep_and_drop(pair[0], pair[1])
            self._merge(drop, keep)
            changed = True
        return changed

    def _absorb_strays(self) -> bool:
        changed = False
        for speaker in sorted(self._centroids):
            if len(self._centroids) < 2 or speaker not in self._centroids:
                continue
            reliable = [e for e in self._members(speaker) if e.reliable]
            if (
                len(reliable) > 1
                or self._reliable_seconds(speaker) >= STRAY_SPEAKER_SECONDS
            ):
                continue
            target, sim = self._nearest(self._centroids[speaker], exclude=speaker)
            if target is not None and sim >= self.threshold - SHORT_SEGMENT_ALLOWANCE:
                self._merge(speaker, target)
                changed = True
        return changed

    def _enforce_cap(self) -> bool:
        changed = False
        while (
            self.max_speakers is not None and len(self._centroids) > self.max_speakers
        ):
            pair = self._closest_pair()
            if pair is None:
                break
            keep, drop = self._keep_and_drop(pair[0], pair[1])
            self._merge(drop, keep)
            changed = True
        return changed

    def _reassign(self) -> bool:
        changed = False
        for entry in self._entries.values():
            if entry.vector is None:
                continue
            best, sim = self._nearest(entry.vector)
            if best is None or best == entry.speaker:
                continue
            if entry.speaker is None:
                needed = self.threshold - (
                    0.0 if entry.reliable else SHORT_SEGMENT_ALLOWANCE
                )
                if sim >= needed:
                    entry.speaker = best
                    changed = True
                continue
            current = self._centroids.get(entry.speaker)
            current_sim = (
                float(np.dot(entry.vector, current)) if current is not None else -1.0
            )
            if sim >= current_sim + REASSIGN_MARGIN:
                entry.speaker = best
                changed = True
        if changed:
            self._recompute_all()
            self._drop_empty()
        return changed

    def _drop_empty(self) -> None:
        occupied = {e.speaker for e in self._entries.values()}
        for speaker in [s for s in self._centroids if s not in occupied]:
            del self._centroids[speaker]


def _unit(embedding: Sequence[float] | None) -> np.ndarray | None:
    if embedding is None:
        return None
    vector = np.asarray(embedding, dtype=np.float64).reshape(-1)
    if vector.size == 0 or not np.all(np.isfinite(vector)):
        return None
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        return None
    return vector / norm
