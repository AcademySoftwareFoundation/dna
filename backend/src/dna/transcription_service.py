"""Transcription service for managing Vexa subscriptions and segment processing."""

import logging
from datetime import datetime, timezone
from typing import Any

from dna.audio_recordings import AudioRecordingManager
from dna.events import EventPublisher, EventType, get_event_publisher
from dna.in_review_history import split_by_in_review
from dna.models.session import Session
from dna.models.stored_segment import StoredSegmentCreate
from dna.models.transcription import MeetingMode
from dna.storage_providers.storage_provider_base import (
    StorageProviderBase,
    get_storage_provider,
)
from dna.transcription_providers.transcription_provider_base import (
    TranscriptionProviderBase,
    get_transcription_provider,
)

logger = logging.getLogger(__name__)

_service: "TranscriptionService | None" = None


class TranscriptionService:
    """Service for managing transcription subscriptions and processing segments."""

    def __init__(
        self,
        transcription_provider: TranscriptionProviderBase | None = None,
        storage_provider: StorageProviderBase | None = None,
        event_publisher: EventPublisher | None = None,
    ):
        # The video-conference provider. Providers for other meeting modes
        # are created on first use; see ``provider_for``.
        self.transcription_provider = transcription_provider
        self.storage_provider = storage_provider
        self.event_publisher = event_publisher
        self._mode_providers: dict[MeetingMode, TranscriptionProviderBase] = {}
        self.recordings = AudioRecordingManager(self)
        self._subscribed_meetings: set[str] = set()
        self._meeting_to_session: dict[str, str] = {}

    def provider_for(self, mode: MeetingMode) -> TranscriptionProviderBase:
        """The transcription provider for a meeting mode.

        The mode is chosen per session, so one deployment can run a provider
        for each side by side.
        """
        if mode == MeetingMode.VIDEO_CONFERENCE:
            if self.transcription_provider is None:
                self.transcription_provider = get_transcription_provider()
            return self.transcription_provider
        provider = self._mode_providers.get(mode)
        if provider is None:
            provider = get_transcription_provider(mode)
            self._mode_providers[mode] = provider
        return provider

    async def init_providers(self) -> None:
        """Initialize providers if not already set."""
        logger.info("Initializing transcription service providers...")
        if self.transcription_provider is None:
            self.transcription_provider = get_transcription_provider()
        if self.storage_provider is None:
            self.storage_provider = get_storage_provider()
        if self.event_publisher is None:
            self.event_publisher = get_event_publisher()
        logger.info("Transcription service providers initialized")

    async def resubscribe_to_active_meetings(self) -> None:
        """Resubscribe to any active meetings on startup for recovery."""
        if self.transcription_provider is None or self.storage_provider is None:
            logger.error("Providers not initialized, cannot resubscribe")
            return

        logger.info("Checking for active meetings to resubscribe...")

        try:
            active_bots = await self.transcription_provider.get_active_bots()
            if not active_bots:
                logger.info("No active meetings found")
                return

            logger.info(
                "Found %d active bot(s), attempting to resubscribe", len(active_bots)
            )

            for bot in active_bots:
                platform = bot.get("platform", "")
                native_meeting_id = bot.get("native_meeting_id", "")
                status = bot.get("status", "")

                if not platform or not native_meeting_id:
                    logger.warning(
                        "Skipping bot with missing platform/meeting_id: %s", bot
                    )
                    continue

                if status in ("completed", "failed", "stopped"):
                    logger.debug(
                        "Skipping inactive bot %s:%s (status: %s)",
                        platform,
                        native_meeting_id,
                        status,
                    )
                    continue

                dna_session = await self.storage_provider.get_session_by_meeting_id(
                    native_meeting_id
                )
                if dna_session is None:
                    logger.warning(
                        "No DNA session found for meeting %s, skipping",
                        native_meeting_id,
                    )
                    continue

                meeting_key = f"{platform}:{native_meeting_id}"
                self._meeting_to_session[meeting_key] = dna_session.id

                internal_meeting_id = (
                    dna_session.vexa_meeting_id
                    or bot.get("meeting_id")
                    or bot.get("id")
                )
                if internal_meeting_id is not None:
                    self.transcription_provider.register_meeting_id_mapping(
                        internal_meeting_id, platform, native_meeting_id
                    )

                logger.info(
                    "Resubscribing to meeting %s (session_id: %s, vexa_id: %s, status: %s)",
                    meeting_key,
                    dna_session.id,
                    internal_meeting_id,
                    status,
                )

                try:
                    await self.transcription_provider.subscribe_to_meeting(
                        platform=platform,
                        meeting_id=native_meeting_id,
                        on_event=self._on_vexa_event,
                    )
                    self._subscribed_meetings.add(meeting_key)
                    logger.info("Successfully resubscribed to meeting: %s", meeting_key)

                    if self.event_publisher:
                        await self.event_publisher.publish(
                            EventType.BOT_STATUS_CHANGED,
                            {
                                "platform": platform,
                                "meeting_id": native_meeting_id,
                                "session_id": dna_session.id,
                                "playlist_id": dna_session.in_review_playlist_id,
                                "status": status,
                                "recovered": True,
                            },
                        )
                        logger.info(
                            "Published recovery status for meeting %s: %s",
                            meeting_key,
                            status,
                        )
                except Exception as e:
                    logger.exception(
                        "Failed to resubscribe to meeting %s: %s", meeting_key, e
                    )

        except Exception as e:
            logger.exception("Error during resubscription: %s", e)

    async def _on_vexa_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Handle events from Vexa and forward to event publisher."""
        if self.event_publisher is None:
            logger.error("Event publisher not initialized")
            return

        if event_type == "transcript.updated":
            await self.on_transcription_updated(payload)
        elif event_type == "bot.status_changed":
            await self.event_publisher.publish(
                EventType.BOT_STATUS_CHANGED,
                payload,
            )
            status = payload.get("status", "").lower()
            if status in ("completed", "failed", "stopped"):
                await self.event_publisher.publish(
                    (
                        EventType.TRANSCRIPTION_COMPLETED
                        if status == "completed"
                        else EventType.TRANSCRIPTION_ERROR
                    ),
                    payload,
                )
                await self.on_transcription_completed(payload)
        else:
            logger.warning("Unknown Vexa event type: %s", event_type)

    async def subscribe_to_meeting(
        self,
        platform: str,
        meeting_id: str,
        session_id: str,
    ) -> None:
        """Subscribe to Vexa updates for a meeting bound to a DNA session."""
        if self.transcription_provider is None:
            logger.error("Transcription provider not initialized")
            return

        meeting_key = f"{platform}:{meeting_id}"
        self._meeting_to_session[meeting_key] = session_id

        if meeting_key in self._subscribed_meetings:
            logger.info("Already subscribed to meeting: %s", meeting_key)
            return

        logger.info(
            "Subscribing to Vexa updates for meeting: %s (session_id: %s)",
            meeting_key,
            session_id,
        )

        try:
            await self.transcription_provider.subscribe_to_meeting(
                platform=platform,
                meeting_id=meeting_id,
                on_event=self._on_vexa_event,
            )
            self._subscribed_meetings.add(meeting_key)
            logger.info("Successfully subscribed to meeting: %s", meeting_key)
        except Exception as e:
            logger.exception("Failed to subscribe to meeting %s: %s", meeting_key, e)

    async def on_transcription_updated(self, payload: dict[str, Any]) -> None:
        """Upsert confirmed segments for the session's in-review pair, then
        broadcast the flat transcript envelope to DNA WS clients.
        """
        if self.storage_provider is None or self.event_publisher is None:
            logger.error("Providers not initialized")
            return

        platform = payload.get("platform", "")
        meeting_id = payload.get("meeting_id", "")
        speaker = payload.get("speaker")
        confirmed: list[dict[str, Any]] = payload.get("confirmed", []) or []
        pending: list[dict[str, Any]] = payload.get("pending", []) or []
        ts = payload.get("ts")

        meeting_key = f"{platform}:{meeting_id}"
        dna_session = await self.storage_provider.get_session_by_meeting_id(meeting_id)
        if dna_session is None:
            logger.warning(
                "No DNA session found for meeting %s, cannot save segments",
                meeting_key,
            )
            return

        if dna_session.transcription_paused:
            logger.debug(
                "Transcription paused for session %s, dropping segments",
                dna_session.id,
            )
            return

        if (
            not dna_session.in_review_playlist_id
            or not dna_session.in_review_version_id
        ):
            logger.warning(
                "Session %s has no in_review playlist/version for meeting %s, "
                "cannot save segments",
                dna_session.id,
                meeting_key,
            )
            return

        await self._store_and_broadcast(
            playlist_id=dna_session.in_review_playlist_id,
            version_id=dna_session.in_review_version_id,
            resumed_at=dna_session.transcription_resumed_at,
            speaker=speaker,
            confirmed=confirmed,
            pending=pending,
            ts=ts,
            session_id=dna_session.id,
            in_review=dna_session,
            speaker_renames=getattr(dna_session, "speaker_renames", None),
        )

    async def ingest_extension_transcript(self, payload: dict[str, Any]) -> int:
        """Ingest a transcript frame produced by the DNA browser extension.

        The extension may send ``session_id`` (preferred) or ``playlist_id``.
        Confirmed segments are upserted and the same flat ``{type:"transcript",
        ...}`` envelope is broadcast to DNA WS clients.

        Returns the number of confirmed segments stored.
        """
        if self.storage_provider is None or self.event_publisher is None:
            logger.error("Providers not initialized")
            return 0

        speaker = payload.get("speaker")
        confirmed: list[dict[str, Any]] = payload.get("confirmed", []) or []
        pending: list[dict[str, Any]] = payload.get("pending", []) or []
        ts = payload.get("ts")

        session_id = payload.get("session_id")
        if session_id:
            dna_session = await self.storage_provider.get_session(str(session_id))
            if dna_session is None:
                logger.warning(
                    "Extension transcript session %s not found, cannot save",
                    session_id,
                )
                return 0
            if dna_session.transcription_paused:
                logger.debug(
                    "Transcription paused for session %s, skipping", dna_session.id
                )
                return 0
            if (
                not dna_session.in_review_playlist_id
                or not dna_session.in_review_version_id
            ):
                logger.warning(
                    "Session %s has no in_review pair, cannot save segments",
                    dna_session.id,
                )
                return 0
            return await self._store_and_broadcast(
                playlist_id=dna_session.in_review_playlist_id,
                version_id=dna_session.in_review_version_id,
                resumed_at=dna_session.transcription_resumed_at,
                speaker=speaker,
                confirmed=confirmed,
                pending=pending,
                ts=ts,
                session_id=dna_session.id,
                in_review=dna_session,
                speaker_renames=getattr(dna_session, "speaker_renames", None),
            )

        playlist_id = payload.get("playlist_id")
        if playlist_id is None:
            logger.warning(
                "Extension transcript missing session_id/playlist_id, cannot save"
            )
            return 0

        # Legacy extension frames: look up an implicit session for the playlist
        # or fall back to any session whose in_review playlist matches.
        return await self._store_extension_by_playlist(
            str(playlist_id), speaker, confirmed, pending, ts
        )

    async def relabel_segments(
        self,
        session_id: str,
        playlist_id: str,
        version_id: str,
        segments: list[dict[str, Any]],
    ) -> int:
        """Store and broadcast corrected speakers for segments already stored.

        Used when a transcriber changes its mind about who spoke. The segments
        go back to the version they were first stored under, which may no
        longer be the session's in-review version. Pause does not apply: this
        corrects what is already in the transcript rather than adding to it.
        User edits and rename rules are honoured as for any transcriber
        update.
        """
        if self.storage_provider is None or self.event_publisher is None:
            logger.error("Providers not initialized")
            return 0
        dna_session = await self.storage_provider.get_session(str(session_id))
        return await self._store_and_broadcast(
            playlist_id=playlist_id,
            version_id=version_id,
            resumed_at=None,
            # No frame speaker: clients key live (pending) text by it, and a
            # correction must not disturb the text in progress.
            speaker=None,
            confirmed=segments,
            pending=[],
            ts=datetime.now(timezone.utc).isoformat(),
            session_id=str(session_id),
            speaker_renames=getattr(dna_session, "speaker_renames", None),
        )

    async def _store_extension_by_playlist(
        self,
        playlist_id: str,
        speaker: Any,
        confirmed: list[dict[str, Any]],
        pending: list[dict[str, Any]],
        ts: Any,
    ) -> int:
        """Resolve in-review from a DNA session that targets this playlist."""
        if self.storage_provider is None:
            return 0
        sessions = await self.storage_provider.get_sessions_containing_playlist(
            playlist_id
        )
        target = next(
            (
                s
                for s in sessions
                if s.in_review_playlist_id == playlist_id
                and s.in_review_version_id
                and not s.transcription_paused
            ),
            None,
        )
        if target is None:
            logger.warning(
                "No DNA session with in_review on playlist %s, cannot save segments",
                playlist_id,
            )
            return 0
        return await self._store_and_broadcast(
            playlist_id=target.in_review_playlist_id or playlist_id,
            version_id=target.in_review_version_id or "",
            resumed_at=target.transcription_resumed_at,
            speaker=speaker,
            confirmed=confirmed,
            pending=pending,
            ts=ts,
            session_id=target.id,
            speaker_renames=getattr(target, "speaker_renames", None),
        )

    async def _store_and_broadcast(
        self,
        playlist_id: str,
        version_id: str,
        resumed_at: datetime | None,
        speaker: Any,
        confirmed: list[dict[str, Any]],
        pending: list[dict[str, Any]],
        ts: Any,
        session_id: str | None = None,
        speaker_renames: list[Any] | None = None,
        in_review: Session | None = None,
    ) -> int:
        """Upsert confirmed segments and broadcast the flat transcript envelope.

        ``playlist_id`` and ``version_id`` are what is in review now. Given
        the session as ``in_review``, each confirmed segment is filed under
        the version that was in review while it was spoken, which is an
        earlier one when the review moved on before the segment arrived.
        Those segments are broadcast in an envelope of their own.

        ``speaker_renames`` are the session's "apply to all" rules. Confirmed
        segments are renamed when stored; the frame speaker and pending
        segments are renamed here so live text shows the chosen name too.
        """
        if self.storage_provider is None or self.event_publisher is None:
            logger.error("Providers not initialized")
            return 0

        renames: dict[str, str] = (
            {r.original: r.name for r in speaker_renames}
            if isinstance(speaker_renames, list)
            else {}
        )
        # Confirmed segments fall back to the frame speaker, so keep the
        # transcriber's value for storage and rename only what is broadcast.
        raw_speaker = speaker
        if renames:
            speaker = renames.get(speaker, speaker)
            pending = [
                {**seg, "speaker": renames.get(seg.get("speaker"), seg.get("speaker"))}
                for seg in pending
            ]

        stored = 0
        # Confirmed segments by the (playlist, version) they are filed under.
        current = (playlist_id, version_id)
        filed: dict[tuple[str, str], list[dict[str, Any]]] = {current: []}

        skipped: list[dict[str, Any]] = []

        for seg in confirmed:
            segment_id = seg.get("segment_id")
            absolute_start_time = seg.get("absolute_start_time")
            text = (seg.get("text") or "").strip()
            if not segment_id or not absolute_start_time or not text:
                skipped.append(seg)
                continue

            if resumed_at is not None:
                try:
                    segment_time = datetime.fromisoformat(
                        absolute_start_time.replace("Z", "+00:00")
                    )
                    resumed_at_aware = (
                        resumed_at
                        if resumed_at.tzinfo is not None
                        else resumed_at.replace(tzinfo=timezone.utc)
                    )
                    if segment_time < resumed_at_aware:
                        skipped.append(seg)
                        continue
                except ValueError:
                    pass

            # One part filed under what is in review now, unless the session
            # says otherwise: an earlier version for a segment that arrived
            # after the review moved on, and a part for each version when it
            # was spoken across a change.
            parts: list[tuple[Any, dict[str, Any]]] = [(current, seg)]
            if in_review is not None:
                parts = split_by_in_review(in_review, seg)

            for spoken, part in parts:
                seg_playlist_id, seg_version_id = (
                    spoken if spoken[0] and spoken[1] else current
                )
                filed.setdefault((seg_playlist_id, seg_version_id), []).append(part)
                part_id = part["segment_id"]

                segment_create = StoredSegmentCreate(
                    segment_id=part_id,
                    text=(part.get("text") or "").strip(),
                    speaker=part.get("speaker") or raw_speaker,
                    language=part.get("language"),
                    start_time=part.get("start_time"),
                    end_time=part.get("end_time"),
                    completed=True,
                    absolute_start_time=part["absolute_start_time"],
                    absolute_end_time=part.get("absolute_end_time", ""),
                    vexa_updated_at=part.get("updated_at"),
                )

                try:
                    upsert_kwargs: dict[str, Any] = {}
                    if renames:
                        upsert_kwargs["speaker_renames"] = speaker_renames
                    result = await self.storage_provider.upsert_segment(
                        playlist_id=seg_playlist_id,
                        version_id=seg_version_id,
                        segment_id=part_id,
                        data=segment_create,
                        **upsert_kwargs,
                    )
                    stored += 1
                except Exception:
                    logger.exception("Failed to upsert segment %s", part_id)
                    continue

                # The segment carries a user edit, which the upsert preserved.
                # Broadcast the edited values too, or this tick would put the
                # transcriber's text back on every open client.
                stored_segment = result[0] if isinstance(result, tuple) else None
                edited_at = getattr(stored_segment, "edited_at", None)
                if stored_segment is not None and isinstance(edited_at, datetime):
                    original = stored_segment.original
                    part["original"] = original.model_dump() if original else None
                    part["text"] = stored_segment.text
                    part["speaker"] = stored_segment.speaker
                    part["edited_at"] = edited_at.isoformat()
                    part["edited_by"] = stored_segment.edited_by

        # Segments skipped above were never filed; they stay in the envelope
        # for what is in review now, as they always have.
        filed[current] = skipped + filed[current]
        for (seg_playlist_id, seg_version_id), segments in filed.items():
            is_current = (seg_playlist_id, seg_version_id) == current
            envelope: dict[str, Any] = {
                "type": "transcript",
                "speaker": speaker,
                "confirmed": segments,
                # Text still being spoken belongs to what is in review now.
                "pending": pending if is_current else [],
                "playlist_id": seg_playlist_id,
                "version_id": seg_version_id,
                "ts": ts,
            }
            if session_id is not None:
                envelope["session_id"] = session_id
            await self.event_publisher.ws_manager.broadcast(envelope)
        return stored

    async def on_transcription_completed(self, payload: dict[str, Any]) -> None:
        """Handle transcription completion."""
        logger.info("Transcription completed: %s", payload)

        platform = payload.get("platform")
        meeting_id = payload.get("meeting_id")

        if platform and meeting_id:
            meeting_key = f"{platform}:{meeting_id}"

            if meeting_key in self._subscribed_meetings:
                self._subscribed_meetings.discard(meeting_key)
                logger.info(
                    "Removed subscription for completed meeting: %s", meeting_key
                )

            if meeting_key in self._meeting_to_session:
                del self._meeting_to_session[meeting_key]
                logger.info(
                    "Removed session mapping for completed meeting: %s", meeting_key
                )

            if self.transcription_provider:
                try:
                    await self.transcription_provider.unsubscribe_from_meeting(
                        platform=platform, meeting_id=meeting_id
                    )
                    logger.info(
                        "Unsubscribed from Vexa for completed meeting: %s", meeting_key
                    )
                except Exception as e:
                    logger.warning("Failed to unsubscribe from Vexa: %s", e)

    async def close(self) -> None:
        """Clean up resources."""
        logger.info("Closing transcription service...")
        if self.transcription_provider:
            await self.transcription_provider.close()
        for provider in self._mode_providers.values():
            await provider.close()
        self._mode_providers.clear()
        self._subscribed_meetings.clear()
        self._meeting_to_session.clear()
        logger.info("Transcription service closed")


def get_transcription_service() -> TranscriptionService:
    """Get the singleton TranscriptionService instance."""
    global _service
    if _service is None:
        _service = TranscriptionService()
    return _service


def reset_transcription_service() -> None:
    """Reset the singleton for testing purposes."""
    global _service
    _service = None
