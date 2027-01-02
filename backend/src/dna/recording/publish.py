"""Publishing a version's recording clips to the production tracking system.

Each clip becomes a version of its own, linked only from the version's
transcript row (the row is what points at the reviewed version, and through
it the shot). The same for every source of a recording.
"""

import asyncio
import logging
import os
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Optional

from dna.models.published_transcript import PublishedTranscriptUpdate
from dna.models.recording_session import (
    PublishRecordingResponse,
    RecordingClip,
    RecordingSegment,
    RecordingSession,
    RecordingState,
    VersionRecordingClips,
)
from dna.models.session import Session
from dna.prodtrack_providers.shotgrid import RECORDING_CLIPS_FIELD
from dna.recording.clock import as_utc
from dna.storage_providers.storage_provider_base import StorageProviderBase
from dna.transcription_publish import publish_meeting_id, transcript_entity_name

logger = logging.getLogger(__name__)


class NothingToPublishError(Exception):
    """The version has no clips to publish; the message is safe to show."""


class RecordingPublishError(Exception):
    """The tracking system refused a clip; the message is safe to show."""


def _is_published(segment: RecordingSegment) -> bool:
    return bool(segment.published_version_id and segment.published_entity_id)


async def _ready_recordings(
    storage: StorageProviderBase, playlist_id: str
) -> list[tuple[Session, RecordingSession]]:
    """Recordings with clips, of every session the playlist is in."""
    found = []
    for dna_session in await storage.get_sessions_containing_playlist(playlist_id):
        for recording in await storage.get_recording_sessions_for_session(
            dna_session.id, states=[RecordingState.READY.value]
        ):
            found.append((dna_session, recording))
    return found


async def list_playlist_clips(
    storage: StorageProviderBase, playlist_id: str
) -> list[VersionRecordingClips]:
    """The recording clips of each version on a playlist that has any."""
    by_version: dict[str, list[RecordingClip]] = {}
    for _, recording in await _ready_recordings(storage, playlist_id):
        for segment in recording.segments:
            if segment.playlist_id != playlist_id:
                continue
            by_version.setdefault(segment.version_id, []).append(
                RecordingClip(
                    recording_id=recording.id,
                    version_id=segment.version_id,
                    name=segment.name,
                    clip_index=segment.clip_index,
                    duration=segment.end - segment.start,
                    published=_is_published(segment),
                    published_version_id=segment.published_version_id,
                )
            )
    return [
        VersionRecordingClips(version_id=version_id, clips=clips)
        for version_id, clips in by_version.items()
    ]


async def _ensure_row(
    storage: StorageProviderBase,
    prodtrack: Any,
    dna_session: Session,
    recording: RecordingSession,
    playlist_id: str,
    version_id: str,
    author_email: str,
) -> tuple[str, str]:
    """The transcript row a version's clips hang from: (entity type, ID).

    The row published with the version's transcript is used when there is
    one. Otherwise a row with an empty body is created, which a later
    transcript publish fills in.
    """
    meeting_id = publish_meeting_id(dna_session)
    existing = await storage.get_published_transcript(
        playlist_id, version_id, meeting_id
    )
    if existing:
        return existing.entity_type, existing.entity_id

    meeting_date: date = as_utc(recording.t0).date()
    entity_id = await asyncio.to_thread(
        lambda: prodtrack.publish_transcript(
            project_id=dna_session.project_id,
            playlist_id=playlist_id,
            version_id=version_id,
            meeting_id=meeting_id,
            meeting_date=meeting_date,
            platform=dna_session.platform,
            body="",
        )
    )
    entity_type = os.getenv("SHOTGRID_TRANSCRIPT_ENTITY", "CustomEntity01")
    await storage.upsert_published_transcript(
        PublishedTranscriptUpdate(
            playlist_id=playlist_id,
            version_id=version_id,
            meeting_id=meeting_id,
            entity_type=entity_type,
            entity_id=entity_id,
            name=transcript_entity_name(version_id, meeting_date),
            author_email=author_email,
            body_hash=sha256(b"").hexdigest(),
            segments_count=0,
        )
    )
    return entity_type, entity_id


async def _save_segment(
    storage: StorageProviderBase,
    recording: RecordingSession,
    index: int,
    fields: dict[str, Any],
) -> RecordingSegment:
    """Record progress on one clip straight away.

    Saved after each step, so a publish that fails part-way never uploads the
    same clip twice when it is tried again.
    """
    recording.segments[index] = recording.segments[index].model_copy(update=fields)
    await storage.update_recording_session(
        recording.id, {"segments": [s.model_dump() for s in recording.segments]}
    )
    return recording.segments[index]


async def publish_version_recording(
    storage: StorageProviderBase,
    prodtrack: Any,
    playlist_id: str,
    version_id: str,
    author_email: str,
) -> PublishRecordingResponse:
    """Publish every unpublished clip of a version on a playlist.

    Clips already published are left alone, so publishing again only sends
    what is new. Raises ``NothingToPublishError`` when the version has no
    clips, ``RecordingPublishError`` when the tracking system refuses one, and
    ``NotImplementedError`` when the tracking provider cannot publish
    recordings.
    """
    targets = [
        (dna_session, recording, index)
        for dna_session, recording in await _ready_recordings(storage, playlist_id)
        for index, segment in enumerate(recording.segments)
        if segment.playlist_id == playlist_id and segment.version_id == version_id
    ]
    if not targets:
        raise NothingToPublishError("No recording clips for this version")

    published = skipped = 0
    entity_id: Optional[str] = None
    clip_version_ids: list[str] = []

    for dna_session, recording, index in targets:
        segment = recording.segments[index]
        if _is_published(segment):
            skipped += 1
            entity_id = segment.published_entity_id
            clip_version_ids.append(segment.published_version_id)
            continue

        if not segment.published_version_id and not Path(segment.path).is_file():
            raise RecordingPublishError(
                f"The file for clip {segment.name} is no longer on disk"
            )
        try:
            entity_type, entity_id = await _ensure_row(
                storage,
                prodtrack,
                dna_session,
                recording,
                playlist_id,
                version_id,
                author_email,
            )
            if not segment.published_version_id:
                clip_version_id = await asyncio.to_thread(
                    lambda segment=segment, dna_session=dna_session: (
                        prodtrack.publish_recording_clip(
                            project_id=dna_session.project_id,
                            name=segment.name,
                            path=segment.path,
                            author_email=author_email,
                        )
                    )
                )
                segment = await _save_segment(
                    storage, recording, index, {"published_version_id": clip_version_id}
                )
            try:
                await asyncio.to_thread(
                    lambda segment=segment, entity_type=entity_type, entity_id=entity_id: (
                        prodtrack.link_recording_clip(
                            entity_type=entity_type,
                            entity_id=entity_id,
                            clip_version_id=segment.published_version_id,
                        )
                    )
                )
            except NotImplementedError:
                raise
            except Exception as e:
                logger.exception("Could not link clip %s", segment.name)
                raise RecordingPublishError(
                    f"Clip {segment.name} was uploaded but could not be added "
                    f"to the `{RECORDING_CLIPS_FIELD}` field of the transcript "
                    f"entity. Check that the field exists and accepts "
                    f"versions, then publish again: {e}"
                ) from e
        except (NotImplementedError, RecordingPublishError):
            raise
        except Exception as e:
            logger.exception("Could not publish clip %s", segment.name)
            raise RecordingPublishError(
                f"The tracking system did not accept clip {segment.name}: {e}"
            ) from e

        segment = await _save_segment(
            storage,
            recording,
            index,
            {
                "published_entity_id": entity_id,
                "published_at": datetime.now(timezone.utc),
            },
        )
        published += 1
        clip_version_ids.append(segment.published_version_id)

    return PublishRecordingResponse(
        entity_id=entity_id or "",
        outcome="published" if published else "skipped",
        published_count=published,
        skipped_count=skipped,
        clip_version_ids=clip_version_ids,
    )
