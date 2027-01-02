"""FastAPI application entry point."""

import asyncio
import hmac
import json
import logging
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Optional, cast

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    HTTPException,
)
from fastapi import Path as PathParam
from fastapi import Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from dna.audio_recordings import send_to_client
from dna.auth.email import emails_match
from dna.auth_providers.auth_provider_base import AuthProviderBase, get_auth_provider
from dna.cors_settings import get_cors_middleware_kwargs
from dna.email_providers.email_provider_base import (
    EmailProviderBase,
    get_email_provider,
)
from dna.events import EventType, get_event_publisher
from dna.glossary_config import (
    get_default_glossary_global,
    inject_glossaries,
)
from dna.in_review_history import changed_history
from dna.llm_providers.llm_provider_base import LLMProviderBase, get_llm_provider
from dna.meeting_mode import (
    get_transcription_capabilities,
    in_room_transcription_enabled,
)
from dna.models import (
    SCRATCH_VERSION_ID,
    AddVersionToPlaylistRequest,
    Asset,
    BotSession,
    BotStatus,
    CreateNoteRequest,
    CreatePlaylistRequest,
    CreateSessionRequest,
    DispatchBotRequest,
    DraftNote,
    DraftNoteUpdate,
    EnsureSessionForPlaylistRequest,
    FindRequest,
    GenerateNoteRequest,
    GenerateNoteResponse,
    Note,
    NoteQCCheck,
    NoteQCCheckCreate,
    NoteQCCheckUpdate,
    Platform,
    Playlist,
    PlaylistMetadata,
    PlaylistMetadataUpdate,
    Project,
    ProjectGlossary,
    ProjectGlossaryUpdate,
    PublishedTranscriptSummary,
    PublishedTranscriptUpdate,
    PublishNotesRequest,
    PublishNotesResponse,
    PublishTranscriptRequest,
    PublishTranscriptResponse,
    RunQCChecksRequest,
    RunQCChecksResponse,
    SchemaField,
    SearchRequest,
    SearchResult,
    SendSummaryEmailRequest,
    SendSummaryEmailResponse,
    Session,
    SessionInReviewUpdate,
    SessionPlaylistsUpdate,
    SessionTranscriptionUpdate,
    Shot,
    SpeakerRename,
    SpeakerRenameRequest,
    SpeakerRenameResponse,
    StatusOption,
    StoredSegment,
    StoredSegmentEdit,
    Task,
    Transcript,
    TranscriptionLanguagesResponse,
    UpdateEntityRequest,
    UpdateVersionStatusRequest,
    UpdateVersionStatusResponse,
    User,
    UserSettings,
    UserSettingsResponse,
    UserSettingsUpdate,
    Version,
)
from dna.models.entity import ENTITY_MODELS, EntityBase
from dna.models.recording_session import (
    CreateRecordingSessionRequest,
    PublishRecordingRequest,
    PublishRecordingResponse,
    RecordedInReviewChangesRequest,
    RecorderStartRequest,
    RecorderStatus,
    RecordingConfig,
    RecordingSession,
    RecordingState,
    StopRecordingSessionRequest,
    VersionRecordingClips,
)
from dna.models.transcription import (
    DEFAULT_TRANSCRIPTION_LANGUAGE,
    MeetingMode,
    TranscriptionCapabilitiesResponse,
)
from dna.note_prompt_config import get_default_note_prompt
from dna.openapi_schema import error_responses, install_openapi_extras
from dna.prodtrack_providers.prodtrack_provider_base import (
    ProdtrackProviderBase,
    get_prodtrack_provider,
)
from dna.qc.qc_runner import run_qc_checks_for_draft
from dna.recording import av_recording_enabled, live_audio
from dna.recording.ffmpeg import FfmpegError
from dna.recording.ingest import (
    MediaRejectedError,
    can_retry_cut,
    cut_when_ready,
    log_recorded_changes,
    store_media,
)
from dna.recording.paths import (
    allow_any_recording_path,
    recording_root,
    resolve_recording_folder,
)
from dna.recording.publish import (
    NothingToPublishError,
    RecordingPublishError,
    list_playlist_clips,
    publish_version_recording,
)
from dna.recording.remote import (
    NoRecorderError,
    RecorderRefusedError,
    RecorderTimeoutError,
    get_recorder_registry,
    status_of,
)
from dna.recording.service import (
    RecordingConflictError,
    log_in_review_change,
    start_recording,
    stop_recording,
)
from dna.recording.thumbnails import ClipNotFoundError, clip_thumbnail
from dna.session_providers.session_provider_base import (
    SessionProviderBase,
    get_session_provider,
)
from dna.session_service import (
    ensure_implicit_session_for_playlist,
    ensure_session_for_external,
    sync_project_sessions,
)
from dna.storage_providers.storage_provider_base import (
    StorageProviderBase,
    get_storage_provider,
)
from dna.transcription_providers.transcription_provider_base import (
    AudioStreamError,
    TranscriptionProviderBase,
    get_transcription_provider,
)
from dna.transcription_service import TranscriptionService, get_transcription_service

logger = logging.getLogger(__name__)

# API metadata for Swagger documentation
API_TITLE = "DNA Backend"
API_DESCRIPTION = """
## DNA Backend API

HTTP API behind the DNA (Dailies Notes Assistant) web app. Build on it to
read what is in review, write and publish notes, drive meeting transcription,
or feed a transcript in from your own tool.

### Two kinds of endpoint
- **Production Tracking** endpoints proxy the configured provider (ShotGrid,
  or a read-only mock). DNA stores nothing for them; IDs are the provider's
  own, passed through as opaque strings.
- **DNA** endpoints read and write DNA's own storage: draft notes, per-playlist
  review state, transcripts, user settings, QC checks and glossaries. The
  **Publishing** endpoints push that data into the tracking provider.
  **Sessions** read an external session provider (`SESSION_PROVIDER`; 404 when
  it is `none`) and store which playlists belong to a session in DNA.

### Authentication
Send `Authorization: Bearer <token>` on every request except **Health**. The
configured `AUTH_PROVIDER` validates the token (Google OAuth in production)
and extracts the caller's email; most calls only return data when that email
belongs to a user in the tracking provider. Errors are `{"detail": "..."}`.

### Real-time
Events stream out over the `/ws` WebSocket and the browser extension streams
transcripts in over `/transcription/extension/ingest`. WebSockets are not part
of this document; they are described on the docs site.

### Documentation
- **Swagger UI**: Available at `/docs`
- **ReDoc**: Available at `/redoc`
- **OpenAPI JSON**: Available at `/openapi.json`
"""

API_VERSION = "0.1.0"

# Define API tags for organizing endpoints. Each tag belongs to one of the
# groups in dna.openapi_schema.TAG_GROUPS, which says whether it proxies the
# production tracking provider or reads DNA's own storage.
tags_metadata = [
    {
        "name": "Health",
        "description": "Liveness probes. No authentication.",
    },
    {
        "name": "Entities",
        "description": (
            "Generic find and search across entity types in the production "
            "tracking provider."
        ),
    },
    {
        "name": "Playlists",
        "description": (
            "Playlists in the production tracking provider: list, create, "
            "and add versions."
        ),
    },
    {
        "name": "Versions",
        "description": (
            "Versions in the production tracking provider, including status "
            "reads and writes."
        ),
    },
    {
        "name": "Shots",
        "description": "Shots in the production tracking provider.",
    },
    {
        "name": "Assets",
        "description": "Assets in the production tracking provider.",
    },
    {
        "name": "Tasks",
        "description": "Tasks in the production tracking provider.",
    },
    {
        "name": "Notes",
        "description": (
            "Published notes in the production tracking provider. Notes still "
            "being written live under **Draft Notes**."
        ),
    },
    {
        "name": "Attachments",
        "description": (
            "Files staged in DNA, uploaded to the tracking provider when the "
            "draft note that references them is published."
        ),
    },
    {
        "name": "Projects",
        "description": (
            "Projects in the production tracking provider, resolved for a user "
            "by email."
        ),
    },
    {
        "name": "Users",
        "description": "Users in the production tracking provider, looked up by email.",
    },
    {
        "name": "Transcription",
        "description": (
            "Dispatch meeting bots and read the transcript segments DNA stores "
            "per playlist version."
        ),
    },
    {
        "name": "LLM",
        "description": "AI note suggestions from the configured LLM provider.",
    },
    {
        "name": "Draft Notes",
        "description": (
            "Notes being written in DNA, one per (playlist, version, user), "
            "until published to the tracking provider."
        ),
    },
    {
        "name": "Publishing",
        "description": (
            "Push DNA data into the production tracking provider: draft notes "
            "become Notes, transcripts become custom-entity rows."
        ),
    },
    {
        "name": "Playlist Metadata",
        "description": (
            "DNA's review state for a playlist: the version in review, the "
            "linked meeting, session links, and transcription flags."
        ),
    },
    {
        "name": "Sessions",
        "description": (
            "External review sessions from the session provider, and the "
            "playlists DNA has linked to each session. Routes return 404 when "
            "SESSION_PROVIDER is none."
        ),
    },
    {
        "name": "Recording",
        "description": (
            "Audio/video recordings of a review, sent to DNA by a review tool "
            "and cut into one clip per version reviewed. Routes return 404 "
            "unless `DNA_ENABLE_AV_RECORDING=true`."
        ),
    },
    {
        "name": "Project Glossary",
        "description": (
            "Per-project terminology stored in DNA and injected into AI prompts."
        ),
    },
    {
        "name": "User Settings",
        "description": (
            "Per-user preferences stored in DNA, such as the note prompt, "
            "preferred model and transcription language."
        ),
    },
    {
        "name": "Note QC",
        "description": (
            "User-defined LLM quality checks that run against draft notes "
            "before publishing."
        ),
    },
]

DISABLE_DOCS = os.getenv("DISABLE_DOCS", "false").lower() == "true"

app = FastAPI(
    title=API_TITLE,
    description=API_DESCRIPTION,
    version=API_VERSION,
    openapi_tags=tags_metadata,
    docs_url=None if DISABLE_DOCS else "/docs",
    redoc_url=None if DISABLE_DOCS else "/redoc",
    openapi_url=None if DISABLE_DOCS else "/openapi.json",
    contact={
        "name": "DNA Project",
        "url": "https://github.com/AcademySoftwareFoundation/dna",
    },
)
install_openapi_extras(app)

app.add_middleware(CORSMiddleware, **get_cors_middleware_kwargs())


# Security headers middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    return response


# -----------------------------------------------------------------------------
# Dependencies
# -----------------------------------------------------------------------------


@lru_cache
def get_prodtrack_provider_cached() -> ProdtrackProviderBase:
    """Get or create the production tracking provider singleton."""
    return get_prodtrack_provider()


@lru_cache
def get_storage_provider_cached() -> StorageProviderBase:
    """Get or create the storage provider singleton."""
    return get_storage_provider()


@lru_cache
def get_transcription_provider_cached() -> TranscriptionProviderBase:
    """Get or create the transcription provider singleton."""
    return get_transcription_provider()


@lru_cache
def get_llm_provider_cached() -> LLMProviderBase:
    """Get or create the LLM provider singleton."""
    return get_llm_provider()


@lru_cache
def get_email_provider_cached() -> EmailProviderBase:
    """Get or create the email provider singleton."""
    return get_email_provider()


ProdtrackProviderDep = Annotated[
    ProdtrackProviderBase, Depends(get_prodtrack_provider_cached)
]

StorageProviderDep = Annotated[
    StorageProviderBase, Depends(get_storage_provider_cached)
]

TranscriptionProviderDep = Annotated[
    TranscriptionProviderBase, Depends(get_transcription_provider_cached)
]

EmailProviderDep = Annotated[EmailProviderBase, Depends(get_email_provider_cached)]

LLMProviderDep = Annotated[LLMProviderBase, Depends(get_llm_provider_cached)]


@lru_cache
def get_session_provider_cached() -> Optional[SessionProviderBase]:
    """Get or create the session provider singleton.

    Returns None when SESSION_PROVIDER is none (sessions disabled).
    """
    return get_session_provider()


SessionProviderDep = Annotated[
    Optional[SessionProviderBase], Depends(get_session_provider_cached)
]


@lru_cache
def get_transcription_service_cached() -> TranscriptionService:
    """Get or create the transcription service singleton."""
    return get_transcription_service()


TranscriptionServiceDep = Annotated[
    TranscriptionService, Depends(get_transcription_service_cached)
]


# -----------------------------------------------------------------------------
# Authentication
# -----------------------------------------------------------------------------

security = HTTPBearer(auto_error=False)


@lru_cache
def get_auth_provider_cached() -> Optional[AuthProviderBase]:
    """Get or create the auth provider singleton."""
    return get_auth_provider()


AuthProviderDep = Annotated[
    Optional[AuthProviderBase], Depends(get_auth_provider_cached)
]


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    auth_provider: AuthProviderDep = None,
) -> str:
    """Validate the auth token and return the user's email.

    Returns the user's email from the validated token.
    Raises HTTPException 401 if token is missing or invalid.

    When AUTH_PROVIDER=none, authentication is skipped and a placeholder
    email is returned (for development/testing only).
    """
    auth_provider_type = os.getenv("AUTH_PROVIDER", "none")
    if auth_provider_type == "none":
        if credentials and credentials.credentials:
            return auth_provider.get_user_email(credentials.credentials)
        return "anonymous@localhost"

    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Missing authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = auth_provider.validate_token(credentials.credentials)
        # Safely access the email claim to avoid KeyError and return 401 on missing email
        email = claims.get("email") if isinstance(claims, dict) else None
        if not email:
            raise HTTPException(
                status_code=401,
                detail="Missing email claim in authentication token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return email
    except ValueError as e:
        raise HTTPException(
            status_code=401,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        ) from e


CurrentUserDep = Annotated[str, Depends(get_current_user)]


# -----------------------------------------------------------------------------
# Lifecycle events
# -----------------------------------------------------------------------------


@app.on_event("startup")
async def startup_event():
    """Initialize services on startup."""
    service = get_transcription_service()
    await service.init_providers()
    storage = service.storage_provider
    ensure_indexes = getattr(storage, "ensure_indexes", None)
    if callable(ensure_indexes):
        await ensure_indexes()
    await service.resubscribe_to_active_meetings()
    if av_recording_enabled():
        await _fail_interrupted_cuts(storage)


async def _fail_interrupted_cuts(storage: StorageProviderBase) -> None:
    """Mark recordings that were being cut when the backend last stopped.

    Nothing is cutting them any more; as failed they can be cut again.
    """
    try:
        count = await storage.update_recording_sessions_in_state(
            RecordingState.SEGMENTING.value,
            {
                "state": RecordingState.FAILED.value,
                "error": "Cutting was interrupted by a restart. Try again.",
            },
        )
        if count:
            logging.getLogger(__name__).warning(
                "Marked %d recording(s) interrupted while being cut", count
            )
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not check for recordings interrupted while being cut"
        )


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up services on shutdown."""
    service = get_transcription_service()
    await service.close()


# -----------------------------------------------------------------------------
# Health endpoints
# -----------------------------------------------------------------------------


@app.get(
    "/",
    tags=["Health"],
    summary="Root endpoint",
    description="Returns basic API information and version.",
    response_description="API information with name and version",
)
async def root():
    """Root endpoint returning API information."""
    return {"message": "DNA Backend API", "version": API_VERSION}


@app.get(
    "/health",
    tags=["Health"],
    summary="Health check",
    description="Check if the API is running and healthy.",
    response_description="Health status of the API",
)
async def health():
    """Health check endpoint for monitoring and load balancers."""
    return {"status": "healthy"}


@app.post(
    "/test/broadcast-transcript",
    tags=["Testing"],
    summary="Broadcast a synthetic transcript (dev-only).",
    include_in_schema=False,
)
async def test_broadcast_transcript(payload: dict) -> dict:
    """Dev-only endpoint for tests-vm/. Gated by DNA_TESTING_ENABLED=true.

    Forwards the JSON body verbatim to every WebSocket client — lets us
    assert the broadcast shape end-to-end without needing a real meeting.
    """
    if os.getenv("DNA_TESTING_ENABLED", "false").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="Not found")
    publisher = get_event_publisher()
    await publisher.ws_manager.broadcast(payload)
    return {"broadcasted": True, "clients": publisher.ws_manager.connection_count}


MOCK_THUMBNAILS_DIR = (
    Path(__file__).parent / "dna" / "prodtrack_providers" / "mock_data" / "thumbnails"
)
THUMBNAIL_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
THUMBNAIL_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

ATTACHMENT_STORE_DIR = Path(os.getenv("ATTACHMENT_STORE_DIR", "/tmp/dna_attachments"))
ATTACHMENT_STORE_DIR.mkdir(parents=True, exist_ok=True)


@app.post(
    "/api/attachments",
    tags=["Attachments"],
    summary="Stage a file for a note",
    description=(
        "Store an uploaded file on the backend and return an attachment ID. "
        "Put the ID in a draft note's `attachment_ids`; publishing the note "
        "uploads the file to the tracking provider and removes the staged copy."
    ),
    responses={
        200: {
            "description": "Attachment staged",
            "content": {
                "application/json": {
                    "example": {
                        "id": "8c6a2f0e-7d3b-4f1a-9e2c-5b8d1a0c3e47",
                        "filename": "mk020_0010_v003_paintover.png",
                    }
                }
            },
        }
    },
)
async def upload_attachment(
    _: CurrentUserDep,
    file: UploadFile = File(...),
) -> dict:
    """Save an uploaded file and return its attachment ID."""
    attachment_id = str(uuid.uuid4())
    dest_dir = ATTACHMENT_STORE_DIR / attachment_id
    dest_dir.mkdir(parents=True)
    filename = file.filename or "attachment"
    dest_path = dest_dir / filename
    with dest_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"id": attachment_id, "filename": filename}


@app.get(
    "/api/attachments/{attachment_id}",
    tags=["Attachments"],
    summary="Retrieve a staged attachment",
    response_class=FileResponse,
    responses=error_responses(404),
)
async def get_attachment(attachment_id: str, _: CurrentUserDep) -> FileResponse:
    """Return the image file for a staged attachment by ID."""
    attachment_dir = ATTACHMENT_STORE_DIR / attachment_id
    if not attachment_dir.exists():
        raise HTTPException(status_code=404, detail="Attachment not found")
    files = list(attachment_dir.iterdir())
    if not files:
        raise HTTPException(status_code=404, detail="Attachment not found")
    path = files[0]
    suffix = path.suffix.lower()
    media_type = THUMBNAIL_MEDIA_TYPES.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media_type)


@app.delete(
    "/api/attachments/{attachment_id}",
    tags=["Attachments"],
    summary="Delete a staged attachment",
    responses={
        200: {
            "description": "Attachment deleted",
            "content": {
                "application/json": {
                    "example": {"deleted": "8c6a2f0e-7d3b-4f1a-9e2c-5b8d1a0c3e47"}
                }
            },
        },
        **error_responses(404),
    },
)
async def delete_attachment(attachment_id: str, _: CurrentUserDep) -> dict:
    """Delete a staged attachment by ID."""
    attachment_dir = ATTACHMENT_STORE_DIR / attachment_id
    if not attachment_dir.exists():
        raise HTTPException(status_code=404, detail="Attachment not found")
    shutil.rmtree(attachment_dir)
    return {"deleted": attachment_id}


@app.get(
    "/api/mock-thumbnails/{version_id}",
    tags=["Versions"],
    summary="Serve mock thumbnail image",
    description="Returns a thumbnail image for a version from the mock dataset (when using mock prodtrack provider).",
    response_class=FileResponse,
    responses=error_responses(404),
)
async def get_mock_thumbnail(version_id: str):
    """Serve a thumbnail image from mock_data/thumbnails/ for the given version ID."""
    if version_id != Path(version_id).name:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    for ext in THUMBNAIL_EXTENSIONS:
        path = MOCK_THUMBNAILS_DIR / f"{version_id}{ext}"
        if path.is_file():
            media_type = THUMBNAIL_MEDIA_TYPES.get(ext, "image/jpeg")
            return FileResponse(path, media_type=media_type)
    raise HTTPException(status_code=404, detail="Thumbnail not found")


# -----------------------------------------------------------------------------
# WebSocket endpoint
# -----------------------------------------------------------------------------


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time event streaming.

    Clients connect to this endpoint to receive real-time events such as:
    - transcript: Raw Vexa-shaped transcript ticks (flat envelope with
      `speaker`, `confirmed`, `pending`, `playlist_id`, `version_id`, `ts`).
      Consumed by the frontend `TranscriptManager`.
    - bot.status_changed: Bot status updates
    - transcription.completed / transcription.error: Transcription lifecycle events
    - session.in_review_changed: Session in-review version or pin state changed
    - recording.status_changed: A recording of a session started, stopped or
      failed (`recording_id`, `session_id`, `state`, `error`)
    - recording.recorder_changed: A recorder that DNA can ask to start and
      stop recording connected to a session, left it, was paused or
      reported what it is doing (`session_id`, `connected`, `user`,
      `source`, `connected_at`, `paused`, `phase`, `progress`, `microphone`)
    - segment.updated: A user edited or reverted a stored transcript segment
      (`playlist_id`, `version_id`, `segment`)
    - speakers.renamed: A speaker was renamed across a session's segments
      (`playlist_ids`, `original`, `name`); clients should reload segments

    Most events use `{"type": "event.type", "payload": {...}}`. The
    `transcript` event is flat — the whole message IS the payload so it can
    be fed to `TranscriptManager.handleMessage()` without reshaping.
    """
    event_publisher = get_event_publisher()
    ws_manager = event_publisher.ws_manager

    await ws_manager.connect(websocket)
    try:
        while True:
            try:
                await websocket.receive_text()
            except WebSocketDisconnect:
                break
    finally:
        await ws_manager.disconnect(websocket)


# -----------------------------------------------------------------------------
# Entity endpoints
# -----------------------------------------------------------------------------


def _additional_fields_query(
    additional_fields: Optional[str] = Query(
        None,
        description=(
            "Comma-separated provider field codes to return in "
            "additional_fields. These are fields that are not part of the "
            "DNA entity model, for example 'sg_cut_in,sg_cut_out'."
        ),
    ),
) -> Optional[list[str]]:
    codes = [part.strip() for part in (additional_fields or "").split(",")]
    return [code for code in codes if code] or None


AdditionalFieldsDep = Annotated[Optional[list[str]], Depends(_additional_fields_query)]


def _require_entity_type(entity_type: str) -> str:
    """Normalise an entity type and reject ones DNA does not model."""
    normalized = entity_type.lower()
    if normalized not in ENTITY_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported entity type: '{entity_type}'. "
            f"Supported types: {list(ENTITY_MODELS.keys())}",
        )
    return normalized


@app.get(
    "/version/{version_id}",
    tags=["Versions"],
    summary="Get a version by ID",
    description="Retrieve version information from the production tracking system.",
    response_model=Version,
    responses=error_responses(404),
)
async def get_version(
    version_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Version:
    """Get a version entity by its ID."""
    try:
        return cast(
            Version,
            provider.get_entity(
                "version",
                version_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/playlist/{playlist_id}",
    tags=["Playlists"],
    summary="Get a playlist by ID",
    description="Retrieve playlist information including linked versions.",
    response_model=Playlist,
    responses=error_responses(404),
)
async def get_playlist(
    playlist_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Playlist:
    """Get a playlist entity by its ID."""
    try:
        return cast(
            Playlist,
            provider.get_entity(
                "playlist",
                playlist_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/shot/{shot_id}",
    tags=["Shots"],
    summary="Get a shot by ID",
    description="Retrieve shot information from the production tracking system.",
    response_model=Shot,
    responses=error_responses(404),
)
async def get_shot(
    shot_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Shot:
    """Get a shot entity by its ID."""
    try:
        return cast(
            Shot,
            provider.get_entity(
                "shot",
                shot_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/asset/{asset_id}",
    tags=["Assets"],
    summary="Get an asset by ID",
    description="Retrieve asset information from the production tracking system.",
    response_model=Asset,
    responses=error_responses(404),
)
async def get_asset(
    asset_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Asset:
    """Get an asset entity by its ID."""
    try:
        return cast(
            Asset,
            provider.get_entity(
                "asset",
                asset_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/task/{task_id}",
    tags=["Tasks"],
    summary="Get a task by ID",
    description="Retrieve task information from the production tracking system.",
    response_model=Task,
    responses=error_responses(404),
)
async def get_task(
    task_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Task:
    """Get a task entity by its ID."""
    try:
        return cast(
            Task,
            provider.get_entity(
                "task",
                task_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/note/{note_id}",
    tags=["Notes"],
    summary="Get a note by ID",
    description="Retrieve note information from the production tracking system.",
    response_model=Note,
    responses=error_responses(404),
)
async def get_note(
    note_id: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    additional_fields: AdditionalFieldsDep,
) -> Note:
    """Get a note entity by its ID."""
    try:
        return cast(
            Note,
            provider.get_entity(
                "note",
                note_id,
                additional_fields=additional_fields,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/schema/{entity_type}",
    tags=["Entities"],
    summary="Get the field schema for an entity type",
    description=(
        "Return provider fields that are not part of the DNA model for this "
        "entity type. DNA fields (name, status, and so on) are omitted unless "
        "include_dna_fields is set, in which case they are returned with "
        "source 'dna'. Linked fields (for example a version's task) are "
        "returned as read-only."
    ),
    response_model=list[SchemaField],
)
async def get_entity_schema(
    entity_type: str,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
    project_id: Optional[str] = Query(
        None,
        description=(
            "Project ID as issued by the production tracking provider. "
            "When set, choice values that vary by project are scoped to it."
        ),
    ),
    include_dna_fields: bool = Query(
        False,
        description=(
            "Also return fields that are on the DNA model, tagged with "
            "source 'dna' and keyed by the DNA attribute name."
        ),
    ),
) -> list[SchemaField]:
    """Return the field schema for an entity type."""
    normalized = _require_entity_type(entity_type)
    try:
        return provider.get_schema(
            normalized, project_id, include_dna_fields=include_dna_fields
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.patch(
    "/entities/{entity_type}/{entity_id}",
    tags=["Entities"],
    summary="Update an entity",
    description=(
        "Update DNA fields and provider-specific additional fields on an "
        "existing entity. Linked fields cannot be changed through fields."
    ),
    response_model=EntityBase,
)
async def update_entity(
    entity_type: str,
    entity_id: str,
    request: UpdateEntityRequest,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> EntityBase:
    """Update DNA fields and provider fields that are not on the model."""
    normalized = _require_entity_type(entity_type)
    try:
        return provider.update_entity(
            normalized,
            entity_id,
            request.fields,
            request.additional_fields,
        )
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# -----------------------------------------------------------------------------
# Entity creation endpoints (POST)
# -----------------------------------------------------------------------------


def _draft_note_links(note: DraftNote) -> list[EntityBase]:
    """Resolve a draft's links to entity stubs.

    Skips sentinel ids (e.g. the scratch pseudo-version) that don't exist in
    the tracking system. ENTITY_MODELS is keyed lowercase while links store
    the capitalized type from search results ("Shot"), so normalise first.
    """
    links: list[EntityBase] = []
    for link in note.links or []:
        if link.entity_id == SCRATCH_VERSION_ID:
            continue
        model_class = ENTITY_MODELS.get(link.entity_type.lower())
        if model_class:
            links.append(model_class(id=link.entity_id))
    return links


def _add_context_links(
    links: list[EntityBase],
    note: DraftNote,
    playlist_id: str,
    prodtrack: ProdtrackProviderBase,
) -> None:
    """Ensure a version note also links its playlist and parent Shot/Asset."""
    if not any(isinstance(link, Playlist) and link.id == playlist_id for link in links):
        links.append(_create_stub_entity("Playlist", playlist_id))

    version = prodtrack.get_entity("version", note.version_id, resolve_links=False)
    if version and version.entity:
        if not any(
            link.id == version.entity.id and link.type == version.entity.type
            for link in links
        ):
            links.append(version.entity)


def _create_stub_entity(entity_type: str, entity_id: str) -> EntityBase:
    """Create a minimal entity stub for linking purposes."""
    entity_map = {
        "Version": Version,
        "Playlist": Playlist,
        "Shot": Shot,
        "Asset": Asset,
        "Task": Task,
        "Note": Note,
    }
    model_class = entity_map.get(entity_type)
    if model_class is None:
        raise ValueError(f"Unknown entity type: {entity_type}")

    if entity_type == "Playlist":
        return model_class(id=entity_id, code="stub")
    return model_class(id=entity_id, name="stub")


@app.post(
    "/note",
    tags=["Notes"],
    summary="Create a new note",
    description="Create a new note in the production tracking system.",
    response_model=Note,
    status_code=201,
    responses=error_responses(400),
)
async def create_note(
    request: CreateNoteRequest, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> Note:
    """Create a new note entity."""
    try:
        note_links = []
        if request.note_links:
            for link in request.note_links:
                note_links.append(_create_stub_entity(link.type, link.id))

        note = Note(
            id="",
            subject=request.subject,
            content=request.content,
            project=request.project,
            note_links=note_links,
            additional_fields=request.additional_fields or {},
        )
        return cast(Note, provider.add_entity("note", note))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# -----------------------------------------------------------------------------
# Find endpoint
# -----------------------------------------------------------------------------


@app.post(
    "/find",
    tags=["Entities"],
    summary="Find entities",
    description=(
        "Search for entities matching the given filters. Each filter is a "
        "`{field, operator, value}` triple using DNA field names; the provider "
        "translates it to its native query (for ShotGrid, the same shape as "
        "`shotgun_api3` filters). Supported entity types: project, shot, asset, "
        "note, task, version, playlist, user."
    ),
    response_model=list[EntityBase],
    responses=error_responses(400),
)
async def find_entities(
    request: FindRequest, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[EntityBase]:
    """Find entities matching the given filters."""
    entity_type = request.entity_type.lower()

    if entity_type not in ENTITY_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported entity type: '{request.entity_type}'. "
            f"Supported types: {list(ENTITY_MODELS.keys())}",
        )

    try:
        filters = [f.model_dump() for f in request.filters]
        return provider.find(
            entity_type, filters, additional_fields=request.additional_fields
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post(
    "/search",
    tags=["Entities"],
    summary="Search entities across multiple types",
    description="Unified search endpoint for @mentions and entity linking.",
    response_model=dict[str, list[SearchResult]],
    responses=error_responses(400),
)
async def search_entities(
    request: SearchRequest, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> dict[str, list[SearchResult]]:
    """Search for entities across multiple entity types."""
    # Validate entity types
    for entity_type in request.entity_types:
        if entity_type.lower() not in ENTITY_MODELS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported entity type: '{entity_type}'. "
                f"Supported types: {list(ENTITY_MODELS.keys())}",
            )

    try:
        results = provider.search(
            query=request.query,
            entity_types=[et.lower() for et in request.entity_types],
            project_id=request.project_id,
            limit=request.limit,
        )
        return {"results": results}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get(
    "/version-statuses",
    tags=["Versions"],
    summary="Get valid version statuses",
    description="Get valid status options for versions from the production tracking system.",
    response_model=list[StatusOption],
    responses=error_responses(400),
)
async def get_version_statuses(
    provider: ProdtrackProviderDep,
    project_id: Optional[str] = None,
) -> list[StatusOption]:
    """Get valid status options for versions."""
    try:
        statuses = provider.get_version_statuses(project_id)
        return [StatusOption(**s) for s in statuses]
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.patch(
    "/versions/{version_id}/status",
    tags=["Versions"],
    summary="Update a version's status",
    description="Set the status of a version in the production tracking system.",
    response_model=UpdateVersionStatusResponse,
    responses=error_responses(400, 502),
)
async def update_version_status(
    version_id: str,
    request: UpdateVersionStatusRequest,
    provider: ProdtrackProviderDep,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> UpdateVersionStatusResponse:
    """Update the status of a version without publishing a note."""
    try:
        success = provider.update_version_status(version_id, request.status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not success:
        raise HTTPException(status_code=502, detail="Failed to update version status")
    if request.playlist_id is not None:
        # Pending draft status intents for this version are fulfilled or
        # obsolete now; clear them without touching note publish state.
        await storage.clear_draft_version_status(request.playlist_id, version_id)
    return UpdateVersionStatusResponse(success=True)


# -----------------------------------------------------------------------------
# User endpoints
# -----------------------------------------------------------------------------


@app.get(
    "/users/{user_email}",
    tags=["Users"],
    summary="Get user by email",
    description="Retrieve user information by their email address.",
    response_model=User,
    responses=error_responses(404),
)
async def get_user_by_email(
    user_email: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> User:
    """Get a user by their email address."""
    try:
        return provider.get_user_by_email(user_email)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# -----------------------------------------------------------------------------
# Project endpoints
# -----------------------------------------------------------------------------


@app.get(
    "/projects/user/{user_email}",
    tags=["Projects"],
    summary="Get projects for a user",
    description=(
        "Retrieve all projects accessible by the specified user email. This is "
        "also how DNA checks that a signed-in email is known to the tracking "
        "provider: an unknown email returns 404."
    ),
    response_model=list[Project],
    responses=error_responses(404),
)
async def get_projects_for_user(
    user_email: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[Project]:
    """Get projects for a user by their email address."""
    try:
        return provider.get_projects_for_user(user_email)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get(
    "/projects/{project_id}/playlists",
    tags=["Playlists"],
    summary="Get playlists for a project",
    description="Retrieve all playlists for the specified project.",
    response_model=list[Playlist],
    responses=error_responses(404),
)
async def get_playlists_for_project(
    project_id: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[Playlist]:
    """Get playlists for a project."""
    try:
        return provider.get_playlists_for_project(project_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post(
    "/projects/{project_id}/playlists",
    tags=["Playlists"],
    summary="Create a playlist",
    description="Create a new playlist in the production tracking system.",
    response_model=Playlist,
    responses=error_responses(400, 404),
)
async def create_playlist(
    project_id: str,
    request: CreatePlaylistRequest,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> Playlist:
    """Create a new playlist in a project."""
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Playlist name is required")
    try:
        return provider.create_playlist(project_id, name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post(
    "/playlists/{playlist_id}/send-summary-email",
    tags=["Playlists"],
    summary="Send summary email for a playlist",
    description="Send a summary email for a playlist with all versions and draft notes.",
    response_model=SendSummaryEmailResponse,
    responses=error_responses(400, 404, 500),
)
async def send_summary_email(
    playlist_id: str,
    request: SendSummaryEmailRequest,
    email_provider: EmailProviderDep,
    prodtrack: ProdtrackProviderDep,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> SendSummaryEmailResponse:
    """Send a summary email for a playlist."""
    try:
        playlist = prodtrack.get_entity("playlist", playlist_id)
        if not playlist:
            raise HTTPException(status_code=404, detail="Playlist not found")

        project_ref = getattr(playlist, "project", None)
        project_id = project_ref.get("id") if isinstance(project_ref, dict) else None
        if not project_id:
            raise HTTPException(status_code=404, detail="Project not found")

        project = prodtrack.get_entity("project", project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        versions = prodtrack.get_versions_for_playlist(playlist_id)
        drafts = await storage.get_draft_notes_for_playlist(playlist_id)

        # build_message only uses sent_by.email; the caller's email is all we have.
        subject, _text_content, html_content = await email_provider.build_message(
            playlist=playlist,
            project=project,
            sent_by=User(id="", email=current_user),
            versions=versions,
            drafts=drafts,
            playlist_url=request.playlist_url,
        )

        message_id = await email_provider.send(
            to=request.to_email,
            subject=subject,
            html_content=html_content,
            cc=request.cc_email,
        )

        return SendSummaryEmailResponse(
            success=True,
            message_id=message_id,
            sent_at=datetime.now(timezone.utc),
        )

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get(
    "/projects/{project_id}/glossary",
    tags=["Project Glossary"],
    summary="Get a project's glossary",
    description=(
        "Retrieve the production-specific glossary for a project. Returns an "
        "empty glossary when none has been saved yet."
    ),
    response_model=ProjectGlossary,
)
async def get_project_glossary(
    project_id: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> ProjectGlossary:
    """Get a project's glossary (empty when not yet configured)."""
    from datetime import datetime, timezone

    stored = await provider.get_project_glossary(project_id)
    if stored is None:
        now = datetime.now(timezone.utc)
        return ProjectGlossary(
            _id="",
            project_id=project_id,
            content="",
            updated_at=now,
            created_at=now,
        )
    return stored


@app.put(
    "/projects/{project_id}/glossary",
    tags=["Project Glossary"],
    summary="Create or update a project's glossary",
    description="Save the production-specific glossary for a project.",
    response_model=ProjectGlossary,
)
async def upsert_project_glossary(
    project_id: str,
    data: ProjectGlossaryUpdate,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> ProjectGlossary:
    """Create or update a project's glossary."""
    return await provider.upsert_project_glossary(project_id, data)


@app.get(
    "/playlists/{playlist_id}/versions",
    tags=["Versions"],
    summary="Get versions for a playlist",
    description="Retrieve all versions in the specified playlist.",
    response_model=list[Version],
    responses=error_responses(404),
)
async def get_versions_for_playlist(
    playlist_id: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[Version]:
    """Get versions for a playlist."""
    try:
        return provider.get_versions_for_playlist(playlist_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post(
    "/playlists/{playlist_id}/versions",
    tags=["Playlists"],
    summary="Add a version to a playlist",
    description="Add an existing version to a playlist.",
    response_model=Version,
    responses=error_responses(404),
)
async def add_version_to_playlist(
    playlist_id: str,
    request: AddVersionToPlaylistRequest,
    provider: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> Version:
    """Add an existing version to a playlist."""
    try:
        version = provider.get_entity("version", request.version_id, resolve_links=True)
        provider.add_version_to_playlist(playlist_id, version.id)
        return version
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post(
    "/playlists/{playlist_id}/publish-notes",
    tags=["Publishing"],
    summary="Publish draft notes",
    description=(
        "Publish draft notes to the production tracking system. Only drafts "
        "matching a `(user_email, version_id)` pair in `targets` are "
        "considered; for each pair the most recently updated draft wins.\n\n"
        "Per draft: a new draft creates a Note (authored as the draft owner) "
        "and records its ID; a draft already published and since edited "
        "updates that Note; one with no body but a `version_status` only "
        "updates the version's status; an unchanged published draft is "
        "skipped. Attachments are uploaded and cleared. If the version has a "
        "published transcript, the Note is linked to its newest transcript row "
        "(best effort; a missing row or field is logged and the note still "
        "publishes). Failures are counted in `failed_count` rather than "
        "failing the request, so always check the counts."
    ),
    response_model=PublishNotesResponse,
)
async def publish_notes(
    playlist_id: str,
    request: PublishNotesRequest,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> PublishNotesResponse:
    """Publish draft notes to the production tracking system."""
    # 1. Get all draft notes for this playlist
    all_draft_notes = await storage.get_draft_notes_for_playlist(playlist_id)

    # 2. Filter and deduplicate notes
    # Group by (user, version) and keep only the most recently updated note
    from collections import defaultdict

    notes_by_key = defaultdict(list)
    for note in all_draft_notes:
        key = (note.user_email, note.version_id)
        notes_by_key[key].append(note)

    target_keys = {(t.user_email, t.version_id) for t in request.targets}

    notes_to_publish = []
    for _key, notes in notes_by_key.items():
        # Sort by updated_at descending and take the most recent one
        most_recent = max(notes, key=lambda n: n.updated_at)

        if (most_recent.user_email, most_recent.version_id) not in target_keys:
            continue

        notes_to_publish.append(most_recent)

    # 3. Publish each note
    published_count = 0
    republished_count = 0
    failed_count = 0
    skipped_count = 0

    def _status_to_apply(note) -> Optional[str]:
        """Version status to apply for this note, honoring the allowlist."""
        if not note.version_status:
            return None
        if (
            request.status_version_ids is not None
            and note.version_id not in request.status_version_ids
        ):
            return None
        return note.version_status

    from datetime import datetime, timezone

    def _upload_attachments(sg_note_id: str, attachment_ids: list[str]) -> None:
        """Upload staged attachment files to a ShotGrid note and clean up local files."""
        for attachment_id in attachment_ids:
            attachment_dir = ATTACHMENT_STORE_DIR / attachment_id
            if not attachment_dir.exists():
                continue
            files = list(attachment_dir.iterdir())
            if not files:
                continue
            file_path = files[0]
            prodtrack.attach_file_to_note(
                note_id=sg_note_id,
                file_path=str(file_path),
                display_name=file_path.name,
            )
            shutil.rmtree(attachment_dir)

    for note in notes_to_publish:
        try:
            # Scratch notes belong to the playlist itself: no version, so no
            # version status to apply.
            is_scratch = note.version_id == SCRATCH_VERSION_ID
            status_to_apply = None if is_scratch else _status_to_apply(note)

            # Skip notes with no meaningful content to publish
            has_body = (note.content and note.content.strip()) or (
                note.subject and note.subject.strip()
            )
            if not has_body and not note.attachment_ids and not status_to_apply:
                skipped_count += 1
                continue

            # Status-only change with no note body: update version status without
            # creating or publishing a note, and do not mark the draft as published.
            if not has_body and not note.attachment_ids and status_to_apply:
                prodtrack.update_version_status(note.version_id, status_to_apply)
                skipped_count += 1
                continue

            if note.published_note_id:
                if note.published and not note.edited and not note.attachment_ids:
                    # Still apply any pending version status change
                    if status_to_apply:
                        prodtrack.update_version_status(
                            note.version_id, status_to_apply
                        )
                    skipped_count += 1
                    continue

                if not note.published or note.edited:
                    links = _draft_note_links(note)
                    if not is_scratch:
                        _add_context_links(links, note, playlist_id, prodtrack)
                    success = prodtrack.update_note(
                        note_id=note.published_note_id,
                        content=note.content,
                        subject=note.subject,
                        version_id=note.version_id,
                        version_status=status_to_apply,
                        links=links,
                    )
                    if not success:
                        failed_count += 1
                        continue

                if note.attachment_ids:
                    _upload_attachments(note.published_note_id, note.attachment_ids)

                republished_count += 1
                update_data = DraftNoteUpdate(
                    published=True,
                    edited=False,
                    published_at=datetime.now(timezone.utc),
                    attachment_ids=[],
                )
                await storage.upsert_draft_note(
                    user_email=note.user_email,
                    playlist_id=note.playlist_id,
                    version_id=note.version_id,
                    data=update_data,
                )
                continue

            links = _draft_note_links(note)

            if is_scratch:
                # The provider links the playlist itself; don't pass it twice
                extra_links = [
                    link
                    for link in links
                    if not (isinstance(link, Playlist) and link.id == playlist_id)
                ]
                note_id = prodtrack.publish_playlist_note(
                    playlist_id=playlist_id,
                    content=note.content,
                    subject=note.subject,
                    to_users=[],
                    cc_users=[],
                    links=extra_links,
                    author_email=note.user_email,
                )
            else:
                _add_context_links(links, note, playlist_id, prodtrack)
                note_id = prodtrack.publish_note(
                    version_id=note.version_id,
                    content=note.content,
                    subject=note.subject,
                    to_users=[],  # TODO: Parse to/cc
                    cc_users=[],
                    links=links,
                    author_email=note.user_email,
                    version_status=status_to_apply,
                )

            if note.attachment_ids:
                _upload_attachments(note_id, note.attachment_ids)

            # Update draft note as published (clear attachment_ids after upload)
            update_data = DraftNoteUpdate(
                published=True,
                edited=False,
                published_at=datetime.now(timezone.utc),
                published_note_id=note_id,
                attachment_ids=[],
            )

            await storage.upsert_draft_note(
                user_email=note.user_email,
                playlist_id=note.playlist_id,
                version_id=note.version_id,
                data=update_data,
            )

            published_count += 1

        except Exception as e:
            print(f"Failed to publish note {note.id}: {e}")
            failed_count += 1

    return PublishNotesResponse(
        published_count=published_count,
        republished_count=republished_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        total=len(notes_to_publish),
    )


def _transcript_publish_enabled() -> bool:
    return os.getenv("DNA_ENABLE_TRANSCRIPT_PUBLISH", "false").lower() == "true"


@app.post(
    "/playlists/{playlist_id}/publish-transcript",
    tags=["Publishing", "Transcription"],
    summary="Publish a version's captured transcript",
    description=(
        "Push the stored transcript for a version to the production tracking "
        "system as a single custom-entity row. Idempotent via body_hash. "
        "Requires `DNA_ENABLE_TRANSCRIPT_PUBLISH=true` on the backend (404 "
        "otherwise) and the playlist to be in a session. A session with no "
        "video-conference meeting, such as an in-room review, is published "
        "under the ID `dna-session-<session id>` with no platform."
    ),
    response_model=PublishTranscriptResponse,
    responses=error_responses(404, 422, 500, 501, 502),
)
async def publish_transcript(
    playlist_id: str,
    request: PublishTranscriptRequest,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    current_user: CurrentUserDep,
) -> PublishTranscriptResponse:
    """Publish one version's transcript; skip when body_hash has not changed."""
    if not _transcript_publish_enabled():
        raise HTTPException(status_code=404, detail="Not Found")

    from dna.transcription_publish import (
        build_transcript_payload,
        publish_meeting_id,
        session_for_publish,
        transcript_entity_name,
    )

    dna_session = session_for_publish(
        await storage.get_sessions_containing_playlist(playlist_id)
    )
    if dna_session is None:
        raise HTTPException(
            status_code=422,
            detail="Playlist is not in a session yet",
        )
    # In-room reviews have no meeting ID or platform; the session stands in
    # for the meeting and the platform is left unset.
    meeting_id = publish_meeting_id(dna_session)

    segments = await storage.get_segments_for_version(playlist_id, request.version_id)
    if not segments:
        raise HTTPException(
            status_code=422,
            detail="No transcript segments stored for this version",
        )

    payload = build_transcript_payload(segments)
    if payload.segments_count == 0:
        # Segments existed but all were whitespace-only; refuse rather than
        # create an empty row.
        raise HTTPException(
            status_code=422,
            detail="All stored segments were empty; nothing to publish",
        )

    existing = await storage.get_published_transcript(
        playlist_id, request.version_id, meeting_id
    )
    if existing and existing.body_hash == payload.body_hash:
        return PublishTranscriptResponse(
            transcript_entity_id=existing.entity_id,
            outcome="skipped",
            skipped_reason="no_changes_since_last_publish",
            segments_count=payload.segments_count,
        )

    try:
        version = prodtrack.get_entity(
            "version", request.version_id, resolve_links=False
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    # Version.project is a dict {type, id, name}, not an object — don't try
    # project_ref.id.
    project_ref = getattr(version, "project", None)
    project_id = project_ref.get("id") if isinstance(project_ref, dict) else None
    if project_id is None:
        raise HTTPException(
            status_code=404,
            detail="Version has no project associated",
        )

    try:
        if existing:
            # Take entity_type from bookkeeping, not env — sites can migrate
            # the slot after the row is created, and the update must still
            # target the original entity.
            updated = prodtrack.update_transcript(
                entity_type=existing.entity_type,
                entity_id=existing.entity_id,
                body=payload.body,
                meeting_date=payload.meeting_date,
            )
            if not updated:
                # Raise (and skip the bookkeeping upsert below) so the next
                # call doesn't see a matching body_hash and incorrectly skip.
                raise HTTPException(
                    status_code=502,
                    detail="Failed to update transcript on the tracking system",
                )
            entity_id = existing.entity_id
            outcome = "updated"
        else:
            entity_id = prodtrack.publish_transcript(
                project_id=project_id,
                playlist_id=playlist_id,
                version_id=request.version_id,
                meeting_id=meeting_id,
                meeting_date=payload.meeting_date,
                platform=dna_session.platform or None,
                body=payload.body,
            )
            outcome = "created"
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e

    entity_type = os.getenv("SHOTGRID_TRANSCRIPT_ENTITY", "CustomEntity01")
    # The row keeps the name it was created with; updates don't rename it.
    name = (existing.name if existing else None) or transcript_entity_name(
        request.version_id, payload.meeting_date
    )
    try:
        await storage.upsert_published_transcript(
            PublishedTranscriptUpdate(
                playlist_id=playlist_id,
                version_id=request.version_id,
                meeting_id=meeting_id,
                entity_type=entity_type,
                entity_id=entity_id,
                name=name,
                author_email=current_user,
                body_hash=payload.body_hash,
                segments_count=payload.segments_count,
            )
        )
    except Exception as e:
        # SG row exists but local bookkeeping didn't make it. The next call
        # with the same body would see existing=None and create a duplicate
        # SG row. Surface entity_id so an operator can reconcile manually,
        # and signal to the client that blind retry is unsafe.
        logger = logging.getLogger(__name__)
        logger.exception(
            "Transcript %s created on tracking system id=%s but local "
            "bookkeeping failed. Next publish will create a duplicate unless "
            "the SG row is removed or the bookkeeping row is written manually.",
            outcome,
            entity_id,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                f"Transcript row {entity_id} was {outcome} on the tracking "
                f"system but local bookkeeping failed ({e.__class__.__name__}). "
                f"Do not retry blindly; reconcile the row manually."
            ),
        ) from e

    return PublishTranscriptResponse(
        transcript_entity_id=entity_id,
        outcome=outcome,
        segments_count=payload.segments_count,
    )


@app.get(
    "/playlists/{playlist_id}/published-transcripts",
    tags=["Publishing", "Transcription"],
    summary="List a playlist's published transcripts",
    description=(
        "Transcript rows already pushed to the production tracking system for "
        "this playlist, with their names. Empty when none were published."
    ),
    response_model=list[PublishedTranscriptSummary],
)
async def get_published_transcripts(
    playlist_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> list[PublishedTranscriptSummary]:
    """List published transcript rows for a playlist."""
    from dna.transcription_publish import (
        build_transcript_payload,
        transcript_entity_name,
    )

    summaries = []
    for row in await storage.get_published_transcripts_for_playlist(playlist_id):
        name = row.name
        if not name:
            # Published before names were recorded: rebuild it the way the row
            # was named, from the first segment's date.
            segments = await storage.get_segments_for_version(
                playlist_id, row.version_id
            )
            name = transcript_entity_name(
                row.version_id, build_transcript_payload(segments).meeting_date
            )
        summaries.append(
            PublishedTranscriptSummary(
                version_id=row.version_id,
                meeting_id=row.meeting_id,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                name=name,
                updated_at=row.updated_at,
            )
        )
    return summaries


# -----------------------------------------------------------------------------
# Draft Notes endpoints
# -----------------------------------------------------------------------------


async def _sync_published_notes(
    playlist_id: str,
    prodtrack: ProdtrackProviderBase,
    storage: StorageProviderBase,
):
    """Sync published notes from ShotGrid to local storage.

    Fetches notes via get_versions_for_playlist (which now populates notes).
    If multiple notes exist for the same version and author, only the most
    recent one is synced.
    """
    try:
        # 1. Get all versions for the playlist (now includes notes)
        versions = prodtrack.get_versions_for_playlist(playlist_id)
        if not versions:
            return

        # 2. Group by (version_id, author_email) and find latest
        # Map: (version_id, author_email) -> Note
        latest_notes: dict[tuple[str, str], Note] = {}

        for version in versions:
            if not version.notes:
                continue

            for note in version.notes:
                if not note.author or not note.author.email:
                    continue

                key = (version.id, note.author.email)
                latest_notes[key] = note

        # 3. Upsert selected notes to storage
        from datetime import datetime, timezone

        for (vid, email), note in latest_notes.items():
            update_data = DraftNoteUpdate(
                content=note.content or "",
                subject=note.subject or "",
                published=True,
                edited=False,
                published_at=datetime.now(timezone.utc),
                published_note_id=note.id,
            )

            await storage.upsert_published_note(
                user_email=email,
                playlist_id=playlist_id,
                version_id=vid,
                data=update_data,
            )

    except Exception as e:
        print(f"Error syncing published notes: {e}")


@app.get(
    "/playlists/{playlist_id}/draft-notes",
    tags=["Draft Notes"],
    summary="Get all draft notes for a playlist",
    description=(
        "Retrieve all users' draft notes for the specified playlist. Before "
        "answering, DNA syncs notes already published on the playlist's "
        "versions from the tracking provider, so notes written elsewhere "
        "appear here as published drafts."
    ),
    response_model=list[DraftNote],
)
async def get_playlist_draft_notes(
    playlist_id: str,
    provider: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> list[DraftNote]:
    """Get all draft notes for a playlist."""
    # Sync published notes first
    await _sync_published_notes(playlist_id, prodtrack, provider)
    return await provider.get_draft_notes_for_playlist(playlist_id)


@app.get(
    "/playlists/{playlist_id}/versions/{version_id}/draft-notes",
    tags=["Draft Notes"],
    summary="Get all draft notes for a version",
    description="Retrieve all users' draft notes for the specified playlist/version.",
    response_model=list[DraftNote],
)
async def get_all_draft_notes(
    playlist_id: str,
    version_id: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> list[DraftNote]:
    """Get all users' draft notes for this playlist/version."""
    return await provider.get_draft_notes_for_version(playlist_id, version_id)


@app.get(
    "/playlists/{playlist_id}/versions/{version_id}/draft-notes/{user_email}",
    tags=["Draft Notes"],
    summary="Get draft note for a user",
    description="Retrieve a specific user's draft note for the playlist/version.",
    response_model=Optional[DraftNote],
)
async def get_draft_note(
    playlist_id: str,
    version_id: str,
    user_email: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> Optional[DraftNote]:
    """Get a specific user's draft note."""
    return await provider.get_draft_note(user_email, playlist_id, version_id)


@app.put(
    "/playlists/{playlist_id}/versions/{version_id}/draft-notes/{user_email}",
    tags=["Draft Notes"],
    summary="Create or update a draft note",
    description=(
        "Create or update a user's draft note for the playlist/version. Only "
        "the fields present in the body change. Use `version_id` `-1` for the "
        "playlist-level scratch note."
    ),
    response_model=DraftNote,
)
async def upsert_draft_note(
    playlist_id: str,
    version_id: str,
    user_email: str,
    data: DraftNoteUpdate,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> DraftNote:
    """Create or update a user's draft note."""

    return await provider.upsert_draft_note(user_email, playlist_id, version_id, data)


@app.delete(
    "/playlists/{playlist_id}/versions/{version_id}/draft-notes/{user_email}",
    tags=["Draft Notes"],
    summary="Delete a draft note",
    description="Delete a user's draft note for the playlist/version.",
    response_model=bool,
    responses=error_responses(404),
)
async def delete_draft_note(
    playlist_id: str,
    version_id: str,
    user_email: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> bool:
    """Delete a user's draft note."""
    deleted = await provider.delete_draft_note(user_email, playlist_id, version_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Draft note not found")
    return True


# -----------------------------------------------------------------------------
# Playlist Metadata endpoints
# -----------------------------------------------------------------------------


@app.get(
    "/playlists/{playlist_id}/metadata",
    tags=["Playlist Metadata"],
    summary="Get playlist metadata",
    description="Retrieve playlist-local metadata (e.g. has_scratch).",
    response_model=Optional[PlaylistMetadata],
)
async def get_playlist_metadata(
    playlist_id: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> Optional[PlaylistMetadata]:
    """Get playlist metadata."""
    return await provider.get_playlist_metadata(playlist_id)


@app.put(
    "/playlists/{playlist_id}/metadata",
    tags=["Playlist Metadata"],
    summary="Create or update playlist metadata",
    description=(
        "Create or update playlist-local metadata (currently ``has_scratch``). "
        "In-review and transcription live on DNA sessions."
    ),
    response_model=PlaylistMetadata,
)
async def upsert_playlist_metadata(
    playlist_id: str,
    data: PlaylistMetadataUpdate,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> PlaylistMetadata:
    """Create or update playlist-local metadata."""
    return await provider.upsert_playlist_metadata(playlist_id, data)


@app.delete(
    "/playlists/{playlist_id}/metadata",
    tags=["Playlist Metadata"],
    summary="Delete playlist metadata",
    description="Delete metadata for a playlist.",
    response_model=bool,
    responses=error_responses(404),
)
async def delete_playlist_metadata(
    playlist_id: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> bool:
    """Delete playlist metadata."""
    deleted = await provider.delete_playlist_metadata(playlist_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Playlist metadata not found")
    return True


# -----------------------------------------------------------------------------
# Session endpoints
# -----------------------------------------------------------------------------


async def _require_dna_session(
    storage: StorageProviderBase, session_id: str
) -> Session:
    session = await storage.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.get(
    "/projects/{project_id}/sessions",
    tags=["Sessions"],
    summary="Get DNA sessions for a project",
    description=(
        "Return DNA sessions for the project. When an external session "
        "provider is configured, catalog entries are synced into DNA first."
    ),
    response_model=list[Session],
)
async def get_sessions_for_project(
    project_id: str,
    provider: SessionProviderDep,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> list[Session]:
    """Get DNA sessions for a project (optionally syncing the external catalog)."""
    return await sync_project_sessions(storage, provider, project_id)


@app.post(
    "/projects/{project_id}/sessions",
    tags=["Sessions"],
    summary="Create a session",
    description=(
        "Create a session. With an external provider, creates in the catalog "
        "then ensures a DNA session. Without a provider, creates a named DNA "
        "session directly."
    ),
    response_model=Session,
    status_code=201,
    responses=error_responses(400, 501),
)
async def create_session(
    project_id: str,
    request: CreateSessionRequest,
    provider: SessionProviderDep,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Create a DNA session (and external catalog entry when configured)."""
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Session name is required")
    if provider is not None:
        try:
            external = provider.create_session(project_id, name)
        except NotImplementedError as e:
            raise HTTPException(
                status_code=501, detail=str(e) or "Not implemented"
            ) from e
        return await ensure_session_for_external(storage, external)
    return await storage.create_session(
        {
            "external_id": None,
            "project_id": project_id,
            "name": name,
            "playlist_ids": [],
        }
    )


@app.post(
    "/sessions/ensure-for-playlist",
    tags=["Sessions"],
    summary="Ensure an implicit DNA session for a playlist",
    description=(
        "Find or create a DNA session with ``external_id=null`` that contains "
        "exactly this playlist. Used when the UI is playlist-first."
    ),
    response_model=Session,
)
async def ensure_session_for_playlist(
    request: EnsureSessionForPlaylistRequest,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Ensure an implicit one-playlist DNA session."""
    return await ensure_implicit_session_for_playlist(
        storage, request.project_id, request.playlist_id
    )


@app.get(
    "/sessions/{session_id}",
    tags=["Sessions"],
    summary="Get a DNA session",
    description="Retrieve one DNA session by internal ID.",
    response_model=Session,
    responses=error_responses(404),
)
async def get_session(
    session_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Get a DNA session by ID."""
    return await _require_dna_session(storage, session_id)


@app.put(
    "/sessions/{session_id}/playlists",
    tags=["Sessions"],
    summary="Replace playlists linked to a session",
    description="Replace the full playlist_ids list on a DNA session.",
    response_model=Session,
    responses=error_responses(404),
)
async def update_session_playlists(
    session_id: str,
    request: SessionPlaylistsUpdate,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Replace playlist links on a DNA session."""
    await _require_dna_session(storage, session_id)
    updated = await storage.update_session(
        session_id, {"playlist_ids": list(request.playlist_ids)}
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return updated


@app.put(
    "/sessions/{session_id}/in-review",
    tags=["Sessions"],
    summary="Set or clear session in-review",
    description=(
        "Update the session in-review playlist/version/pin. While pinned, "
        "moving or clearing in-review returns 409 unless the same request "
        "sets in_review_pinned to false. Broadcasts session.in_review_changed. "
        "While the session is being recorded, each change is also logged to "
        "the recording."
    ),
    response_model=Session,
    responses=error_responses(404, 409),
)
async def update_session_in_review(
    session_id: str,
    data: SessionInReviewUpdate,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Set or clear the in-review state on a DNA session."""
    existing = await _require_dna_session(storage, session_id)
    if data.clear_in_review or data.in_review_version_id is not None:
        if existing.in_review_pinned and data.in_review_pinned is not False:
            clears_or_moves = data.clear_in_review or (
                data.in_review_version_id is not None
                and (
                    data.in_review_version_id != existing.in_review_version_id
                    or data.in_review_playlist_id != existing.in_review_playlist_id
                )
            )
            if clears_or_moves:
                raise HTTPException(
                    status_code=409,
                    detail="The in-review version is pinned; unpin it to change it",
                )

    fields: dict = {}
    if data.clear_in_review:
        fields["in_review_playlist_id"] = None
        fields["in_review_version_id"] = None
        fields["in_review_pinned"] = False
    else:
        if data.in_review_playlist_id is not None:
            fields["in_review_playlist_id"] = data.in_review_playlist_id
        if data.in_review_version_id is not None:
            fields["in_review_version_id"] = data.in_review_version_id
        if data.in_review_pinned is not None:
            fields["in_review_pinned"] = data.in_review_pinned

    history = changed_history(existing, fields)
    if history is not None:
        fields["in_review_history"] = history
    updated = await storage.update_session(session_id, fields) if fields else existing
    if updated is None:
        raise HTTPException(status_code=404, detail="Session not found")

    event_publisher = get_event_publisher()
    await event_publisher.publish(
        EventType.SESSION_IN_REVIEW_CHANGED,
        {
            "session_id": updated.id,
            "in_review_playlist_id": updated.in_review_playlist_id,
            "in_review_version_id": updated.in_review_version_id,
            "in_review_pinned": updated.in_review_pinned,
        },
    )
    if av_recording_enabled():
        await log_in_review_change(storage, updated, data.occurred_at)
    return updated


@app.put(
    "/sessions/{session_id}/transcription",
    tags=["Sessions"],
    summary="Update session transcription state",
    description="Pause/resume transcription or clear meeting fields on a DNA session.",
    response_model=Session,
    responses=error_responses(404),
)
async def update_session_transcription(
    session_id: str,
    data: SessionTranscriptionUpdate,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> Session:
    """Update transcription pause / meeting fields on a DNA session."""
    await _require_dna_session(storage, session_id)
    fields: dict = {}
    unset: dict = {}
    if data.transcription_paused is not None:
        fields["transcription_paused"] = data.transcription_paused
        if data.transcription_paused is False:
            from datetime import datetime, timezone

            fields["transcription_resumed_at"] = datetime.now(timezone.utc)
    if data.clear_resumed_at:
        unset["transcription_resumed_at"] = ""
    if data.clear_meeting:
        fields["meeting_id"] = None
        fields["platform"] = None
        fields["vexa_meeting_id"] = None
    updated = await storage.update_session(
        session_id, fields, unset_fields=unset or None
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return updated


# -----------------------------------------------------------------------------
# Recording endpoints
# -----------------------------------------------------------------------------


def _require_av_recording() -> None:
    if not av_recording_enabled():
        raise HTTPException(status_code=404, detail="Not Found")


async def _require_recording(
    storage: StorageProviderBase, recording_id: str
) -> RecordingSession:
    recording = await storage.get_recording_session(recording_id)
    if recording is None:
        raise HTTPException(status_code=404, detail="Recording not found")
    return recording


@app.get(
    "/recording/config",
    tags=["Recording"],
    summary="Get recording configuration",
    description=(
        "Where this deployment keeps recordings and whether users may choose "
        "a location outside that folder. Returns 404 when recording is off, "
        "which is how clients tell whether to offer recording at all."
    ),
    response_model=RecordingConfig,
    responses=error_responses(404),
)
async def get_recording_config(_: CurrentUserDep) -> RecordingConfig:
    """Report how this deployment keeps recordings."""
    _require_av_recording()
    return RecordingConfig(
        root=str(recording_root()), allow_any_path=allow_any_recording_path()
    )


@app.post(
    "/sessions/{session_id}/recordings",
    tags=["Recording"],
    summary="Start a recording of a session",
    description=(
        "Start a recording session on a DNA session. The sender captures the "
        "media itself and delivers it later; from here on, every in-review "
        "change on the session is logged to the recording so it can be cut "
        "into one clip per version. Returns 409 if the session is already "
        "being recorded. Broadcasts recording.status_changed."
    ),
    response_model=RecordingSession,
    status_code=201,
    responses=error_responses(404, 409),
)
async def create_recording_session(
    session_id: str,
    request: CreateRecordingSessionRequest,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> RecordingSession:
    """Start recording a DNA session."""
    _require_av_recording()
    dna_session = await _require_dna_session(storage, session_id)
    try:
        return await start_recording(storage, dna_session, request, current_user)
    except RecordingConflictError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@app.get(
    "/sessions/{session_id}/recorder",
    tags=["Recording"],
    summary="Get a session's recorder",
    description=(
        "Whether a sender, such as RV, is connected that DNA can ask to start "
        "and stop recording this session. Kept current by the "
        "recording.recorder_changed event."
    ),
    response_model=RecorderStatus,
    responses=error_responses(404),
)
async def get_session_recorder(
    session_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> RecorderStatus:
    """Say whether a recorder is connected to a DNA session."""
    _require_av_recording()
    await _require_dna_session(storage, session_id)
    return status_of(get_recorder_registry().get(session_id))


async def _ask_recorder(
    session_id: str, action: str, user: str, **options: Any
) -> RecorderStatus:
    registry = get_recorder_registry()
    try:
        await getattr(registry, action)(session_id, user, **options)
    except (NoRecorderError, RecorderRefusedError) as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except RecorderTimeoutError as e:
        raise HTTPException(status_code=504, detail=str(e)) from e
    return status_of(registry.get(session_id))


_RECORDER_ACTIONS = {
    "start": (
        "Ask the recorder to start recording",
        "Ask the session's connected recorder to start recording, and wait "
        "for its answer. The recorder starts the recording itself, as if it "
        "had been started there, so recording.status_changed follows. Returns "
        "409 with the reason if no recorder is connected or it could not "
        "start (no microphone, say), and 504 if it does not answer.",
    ),
    "pause": (
        "Pause recording",
        "Ask the recorder to stop the recording under way, and mark the "
        "session's recorder as paused. The recording that was running is "
        "delivered and cut as usual; resuming starts a new one, so a review "
        "paused once has two recordings. Returns 409 with the reason if no "
        "recorder is connected or it is not recording, and 504 if it does "
        "not answer.",
    ),
    "resume": (
        "Resume recording",
        "Ask the recorder to start a new recording after a pause. Returns "
        "409 with the reason if no recorder is connected or it could not "
        "start, and 504 if it does not answer.",
    ),
    "stop": (
        "Ask the recorder to stop recording",
        "Ask the session's connected recorder to stop recording, and wait for "
        "its answer. The recorder then delivers its media as usual. While "
        "paused nothing is recording, and this just ends the pause. Returns "
        "409 with the reason if no recorder is connected or it is not "
        "recording, and 504 if it does not answer.",
    ),
}


def _recorder_action_route(action: str, summary: str, description: str) -> None:
    if action in ("start", "resume"):

        async def ask_session_recorder(
            session_id: str,
            storage: StorageProviderDep,
            current_user: CurrentUserDep,
            request: Optional[RecorderStartRequest] = None,
        ) -> RecorderStatus:
            _require_av_recording()
            await _require_dna_session(storage, session_id)
            audio = (request or RecorderStartRequest()).audio
            return await _ask_recorder(
                session_id, action, current_user, audio=audio.value
            )

    else:

        async def ask_session_recorder(  # type: ignore[misc]
            session_id: str,
            storage: StorageProviderDep,
            current_user: CurrentUserDep,
        ) -> RecorderStatus:
            _require_av_recording()
            await _require_dna_session(storage, session_id)
            return await _ask_recorder(session_id, action, current_user)

    ask_session_recorder.__name__ = f"{action}_session_recorder"
    app.post(
        f"/sessions/{{session_id}}/recorder/{action}",
        tags=["Recording"],
        summary=summary,
        description=description,
        response_model=RecorderStatus,
        responses=error_responses(404, 409, 504),
    )(ask_session_recorder)


for _action, (_summary, _description) in _RECORDER_ACTIONS.items():
    _recorder_action_route(_action, _summary, _description)


@app.get(
    "/sessions/{session_id}/recordings",
    tags=["Recording"],
    summary="List a session's recordings",
    description="Recording sessions of a DNA session, oldest first.",
    response_model=list[RecordingSession],
    responses=error_responses(404),
)
async def get_recording_sessions(
    session_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> list[RecordingSession]:
    """List the recordings of a DNA session."""
    _require_av_recording()
    await _require_dna_session(storage, session_id)
    return await storage.get_recording_sessions_for_session(session_id)


@app.get(
    "/recordings/{recording_id}",
    tags=["Recording"],
    summary="Get a recording",
    description=(
        "One recording session with its state, tracks and the log of "
        "in-review changes made while it was recording."
    ),
    response_model=RecordingSession,
    responses=error_responses(404),
)
async def get_recording_session(
    recording_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> RecordingSession:
    """Get a recording session by ID."""
    _require_av_recording()
    return await _require_recording(storage, recording_id)


@app.post(
    "/recordings/{recording_id}/stop",
    tags=["Recording"],
    summary="Stop a recording",
    description=(
        "Stop a recording session. It then waits for its media; if the media "
        "has already arrived it is cut into clips in the background. Returns "
        "409 if it has already been stopped. Broadcasts "
        "recording.status_changed."
    ),
    response_model=RecordingSession,
    responses=error_responses(404, 409),
)
async def stop_recording_session(
    recording_id: str,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    background: BackgroundTasks,
    _: CurrentUserDep,
    request: Optional[StopRecordingSessionRequest] = None,
) -> RecordingSession:
    """Stop a recording session."""
    _require_av_recording()
    recording = await _require_recording(storage, recording_id)
    try:
        stopped = await stop_recording(
            storage, recording, request.occurred_at if request else None
        )
    except RecordingConflictError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    background.add_task(cut_when_ready, storage, prodtrack, recording_id)
    return stopped


async def _recording_root_for(storage: StorageProviderBase, user_email: str) -> Path:
    """Folder the recordings a user starts are kept under.

    Their chosen location when they have one and the deployment still allows
    it; otherwise the deployment's default, so a setting that has since
    become invalid never loses a recording.
    """
    try:
        settings = await storage.get_user_settings(user_email)
        return resolve_recording_folder(settings.recording_folder if settings else "")
    except Exception:
        logging.getLogger(__name__).warning(
            "Ignoring the recording location of %s; using the default", user_email
        )
        return recording_root()


def _project_label(prodtrack: ProdtrackProviderBase, project_id: str) -> str:
    """Project name for the recording's folder; its ID if the name is unknown."""
    try:
        project = prodtrack.get_entity("project", project_id, resolve_links=False)
    except Exception:
        return project_id
    return getattr(project, "name", None) or project_id


@app.put(
    "/recordings/{recording_id}/media/{part_index}",
    tags=["Recording"],
    summary="Upload a recording's media",
    description=(
        "Upload one media file of a recording as the raw request body (not "
        "multipart), so large files stream straight to disk. A recording "
        "delivered whole is part 0 with `final=true`. Sending a part index "
        "again replaces that file, so a failed upload can be retried. Once a "
        "stopped recording has its final part it is cut into one clip per "
        "visit to a version, in the background; watch "
        "recording.status_changed or poll the recording for `ready`. Returns "
        "409 once cutting has begun and 422 if the body is empty or not "
        "media."
    ),
    response_model=RecordingSession,
    responses=error_responses(404, 409, 422),
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "The media file.",
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
async def upload_recording_media(
    recording_id: str,
    request: Request,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    background: BackgroundTasks,
    _: CurrentUserDep,
    part_index: int = PathParam(
        ge=0, le=9999, description="Position of the file within the recording"
    ),
    start: float = Query(
        default=0.0,
        ge=0,
        description="Seconds from the start of the recording to the file's "
        "first frame",
    ),
    final: bool = Query(
        default=True, description="Whether this is the last media of the recording"
    ),
    track_id: Optional[list[str]] = Query(
        default=None,
        description="Track the file carries; repeat for several. Omit when "
        "the file carries every track of the recording.",
    ),
    filename: Optional[str] = Query(
        default=None,
        max_length=255,
        description="The sender's name for the file. Only its extension is "
        "used, to pick the stored format (default `mp4`).",
    ),
) -> RecordingSession:
    """Store one media file of a recording."""
    _require_av_recording()
    recording = await _require_recording(storage, recording_id)
    dna_session = await _require_dna_session(storage, recording.session_id)
    project_label = dna_session.project_id
    root: Optional[Path] = None
    if not recording.folder:
        project_label = await asyncio.to_thread(
            _project_label, prodtrack, dna_session.project_id
        )
        root = await _recording_root_for(storage, recording.started_by)
    try:
        updated = await store_media(
            storage,
            recording,
            dna_session,
            project_label,
            request.stream(),
            root=root,
            index=part_index,
            start=start,
            final=final,
            track_ids=track_id,
            filename=filename,
        )
    except RecordingConflictError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except (MediaRejectedError, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    background.add_task(cut_when_ready, storage, prodtrack, recording_id)
    return updated


@app.post(
    "/recordings/{recording_id}/events",
    tags=["Recording"],
    summary="Add earlier in-review changes to a recording",
    description=(
        "Add in-review changes that happened earlier to a recording's log, "
        "for a sender that could not report them live with `PUT "
        "/sessions/{session_id}/in-review`. Only the log changes: the "
        "session's current in-review version is not touched and nothing is "
        "broadcast. Returns 409 once cutting has begun."
    ),
    response_model=RecordingSession,
    responses=error_responses(404, 409),
)
async def add_recording_events(
    recording_id: str,
    request: RecordedInReviewChangesRequest,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> RecordingSession:
    """Add past in-review changes to a recording's log."""
    _require_av_recording()
    recording = await _require_recording(storage, recording_id)
    try:
        return await log_recorded_changes(storage, recording, request.events)
    except RecordingConflictError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post(
    "/recordings/{recording_id}/segment",
    tags=["Recording"],
    summary="Retry cutting a failed recording",
    description=(
        "Cut a recording into clips again after a cut that failed, once "
        "whatever caused the failure is fixed. Runs in the background; watch "
        "recording.status_changed or poll the recording. Returns 409 unless "
        "the recording is `failed` and has media."
    ),
    response_model=RecordingSession,
    status_code=202,
    responses=error_responses(404, 409),
)
async def retry_recording_segmentation(
    recording_id: str,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    background: BackgroundTasks,
    _: CurrentUserDep,
) -> RecordingSession:
    """Retry cutting a failed recording."""
    _require_av_recording()
    recording = await _require_recording(storage, recording_id)
    if not can_retry_cut(recording):
        raise HTTPException(
            status_code=409,
            detail="Only a failed recording that has media can be cut again",
        )
    background.add_task(cut_when_ready, storage, prodtrack, recording_id)
    return recording


@app.get(
    "/playlists/{playlist_id}/recordings",
    tags=["Recording"],
    summary="List a playlist's recording clips",
    description=(
        "Recording clips of each version on the playlist that has any, with "
        "whether each has been published. Versions with no clips are left "
        "out. Clients use this to offer recordings when publishing."
    ),
    response_model=list[VersionRecordingClips],
    responses=error_responses(404),
)
async def get_playlist_recording_clips(
    playlist_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
) -> list[VersionRecordingClips]:
    """List the recording clips of a playlist's versions."""
    _require_av_recording()
    return await list_playlist_clips(storage, playlist_id)


@app.get(
    "/recordings/{recording_id}/clips/{version_id}/{clip_index}/thumbnail",
    tags=["Recording"],
    summary="Get a recording clip's thumbnail",
    description=(
        "A JPEG of the middle frame of a clip, 320 pixels wide. It is made "
        "the first time it is asked for and kept beside the clip. Returns "
        "404 if there is no such clip or its file is gone, and 503 if the "
        "frame cannot be read, for example because ffmpeg is not installed."
    ),
    response_class=FileResponse,
    responses=error_responses(404, 503),
)
async def get_recording_clip_thumbnail(
    recording_id: str,
    storage: StorageProviderDep,
    _: CurrentUserDep,
    version_id: str = PathParam(description="Reviewed version the clip shows"),
    clip_index: int = PathParam(
        ge=1, description="Which visit to the version within the recording, from 1"
    ),
) -> FileResponse:
    """Return the thumbnail of one recording clip."""
    _require_av_recording()
    recording = await _require_recording(storage, recording_id)
    try:
        path = await clip_thumbnail(recording, version_id, clip_index)
    except ClipNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except FfmpegError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.post(
    "/playlists/{playlist_id}/publish-recording",
    tags=["Publishing", "Recording"],
    summary="Publish a version's recording clips",
    description=(
        "Upload each unpublished recording clip of a version to the "
        "production tracking system as a version of its own, and add it to "
        "the recordings of the version's transcript row. The clip versions "
        "are not linked to the shot or to the reviewed version; the row "
        "carries that link. If the version's transcript has not been "
        "published, a row with an empty body is created for the clips. Clips "
        "already published are skipped, so repeating the request is safe. "
        "Returns 422 when the version has no clips. The request lasts as "
        "long as the uploads take."
    ),
    response_model=PublishRecordingResponse,
    responses=error_responses(404, 422, 501, 502),
)
async def publish_recording(
    playlist_id: str,
    request: PublishRecordingRequest,
    storage: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    current_user: CurrentUserDep,
) -> PublishRecordingResponse:
    """Publish one version's recording clips."""
    _require_av_recording()
    try:
        return await publish_version_recording(
            storage, prodtrack, playlist_id, request.version_id, current_user
        )
    except NothingToPublishError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e
    except RecordingPublishError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


# -----------------------------------------------------------------------------
# User Settings endpoints
# -----------------------------------------------------------------------------


def _user_settings_to_response(settings: UserSettings) -> UserSettingsResponse:
    """Attach configured default note prompt for API clients (e.g. settings UI)."""
    return UserSettingsResponse(
        _id=settings.id,
        user_email=settings.user_email,
        note_prompt=settings.note_prompt,
        preferred_model=settings.preferred_model,
        default_note_prompt=get_default_note_prompt(),
        regenerate_on_version_change=settings.regenerate_on_version_change,
        regenerate_on_transcript_update=settings.regenerate_on_transcript_update,
        sync_prodtrack_tab_on_version_change=(
            settings.sync_prodtrack_tab_on_version_change
        ),
        prodtrack_page_type=settings.prodtrack_page_type,
        transcription_language=settings.transcription_language,
        meeting_mode=settings.meeting_mode,
        recording_folder=settings.recording_folder,
        updated_at=settings.updated_at,
        created_at=settings.created_at,
    )


def _empty_user_settings_response(user_email: str) -> UserSettingsResponse:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    default = get_default_note_prompt()
    return UserSettingsResponse(
        _id="",
        user_email=user_email,
        note_prompt="",
        preferred_model="",
        default_note_prompt=default,
        regenerate_on_version_change=False,
        regenerate_on_transcript_update=False,
        sync_prodtrack_tab_on_version_change=True,
        prodtrack_page_type="version",
        transcription_language=DEFAULT_TRANSCRIPTION_LANGUAGE,
        updated_at=now,
        created_at=now,
    )


@app.get(
    "/users/{user_email}/settings",
    tags=["User Settings"],
    summary="Get user settings",
    description=(
        "Retrieve settings for a user. When the user has no saved document, "
        "returns default toggles and the configured default note prompt in "
        "`default_note_prompt`; `note_prompt` is empty until the user saves a custom prompt."
    ),
    response_model=UserSettingsResponse,
    responses=error_responses(403),
)
async def get_user_settings(
    user_email: str,
    provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> UserSettingsResponse:
    """Get user settings."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    stored = await provider.get_user_settings(user_email)
    if stored is None:
        return _empty_user_settings_response(user_email)
    return _user_settings_to_response(stored)


@app.put(
    "/users/{user_email}/settings",
    tags=["User Settings"],
    summary="Create or update user settings",
    description=(
        "Create or update settings for a user. Returns 422 if "
        "`recording_folder` is a location this deployment does not allow."
    ),
    response_model=UserSettingsResponse,
    responses=error_responses(403, 422),
)
async def upsert_user_settings(
    user_email: str,
    data: UserSettingsUpdate,
    provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> UserSettingsResponse:
    """Create or update user settings."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    if data.recording_folder:
        try:
            resolve_recording_folder(data.recording_folder)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        data.recording_folder = data.recording_folder.strip()
    updated = await provider.upsert_user_settings(user_email, data)
    return _user_settings_to_response(updated)


@app.delete(
    "/users/{user_email}/settings",
    tags=["User Settings"],
    summary="Delete user settings",
    description="Delete settings for a user.",
    response_model=bool,
    responses=error_responses(403, 404),
)
async def delete_user_settings(
    user_email: str,
    provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> bool:
    """Delete user settings."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    deleted = await provider.delete_user_settings(user_email)
    if not deleted:
        raise HTTPException(status_code=404, detail="User settings not found")
    return True


@app.get(
    "/users/{user_email}/qc-checks",
    tags=["Note QC"],
    summary="List note QC checks",
    response_model=list[NoteQCCheck],
    responses=error_responses(403),
)
async def list_qc_checks(
    user_email: str,
    storage_provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> list[NoteQCCheck]:
    """Return the QC checks a user has defined for their draft notes."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    return await storage_provider.get_qc_checks(user_email)


@app.post(
    "/users/{user_email}/qc-checks",
    tags=["Note QC"],
    summary="Create a note QC check",
    response_model=NoteQCCheck,
    status_code=201,
    responses=error_responses(403),
)
async def create_qc_check(
    user_email: str,
    data: NoteQCCheckCreate,
    storage_provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> NoteQCCheck:
    """Create a QC check that runs against the user's draft notes at publish time."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    return await storage_provider.create_qc_check(user_email, data)


@app.put(
    "/users/{user_email}/qc-checks/{check_id}",
    tags=["Note QC"],
    summary="Update a note QC check",
    response_model=NoteQCCheck,
    responses=error_responses(403, 404),
)
async def update_qc_check(
    user_email: str,
    check_id: str,
    data: NoteQCCheckUpdate,
    storage_provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> NoteQCCheck:
    """Update an existing QC check. Returns 404 if the check does not exist."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    updated = await storage_provider.update_qc_check(user_email, check_id, data)
    if updated is None:
        raise HTTPException(status_code=404, detail="QC check not found")
    return updated


@app.delete(
    "/users/{user_email}/qc-checks/{check_id}",
    tags=["Note QC"],
    summary="Delete a note QC check",
    status_code=204,
    responses=error_responses(403, 404),
)
async def delete_qc_check(
    user_email: str,
    check_id: str,
    storage_provider: StorageProviderDep,
    current_user: CurrentUserDep,
) -> None:
    """Delete a QC check. Returns 404 if the check does not exist."""
    if not emails_match(user_email, current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    deleted = await storage_provider.delete_qc_check(user_email, check_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="QC check not found")


@app.post(
    "/playlists/{playlist_id}/versions/{version_id}/run-qc-checks",
    tags=["Note QC"],
    summary="Run note QC checks for a draft",
    description=(
        "Run the draft owner's enabled QC checks against their draft for this "
        "version, using the stored transcript and version context. "
        "`user_email` in the body names the draft owner, not the caller. "
        "Returns an empty result list when there is no draft."
    ),
    response_model=RunQCChecksResponse,
)
async def run_qc_checks(
    playlist_id: str,
    version_id: str,
    body: RunQCChecksRequest,
    storage_provider: StorageProviderDep,
    prodtrack_provider: ProdtrackProviderDep,
    llm_provider: LLMProviderDep,
    current_user: CurrentUserDep,
) -> RunQCChecksResponse:
    """Run the draft owner's QC checks against their draft note for this version.

    Returns an empty result set if the draft does not exist.
    """
    # Authenticated callers may QC any draft in the playlist (same as publish-notes).
    # body.user_email identifies the draft owner, not the caller.
    draft = await storage_provider.get_draft_note(
        body.user_email, playlist_id, version_id
    )
    if draft is None:
        return RunQCChecksResponse(results=[])
    checks = await storage_provider.get_qc_checks(body.user_email)
    segments = await storage_provider.get_segments_for_version(playlist_id, version_id)
    transcript = TranscriptionProviderBase.build_transcript_text(segments)
    version = cast(
        Version,
        prodtrack_provider.get_entity("version", version_id, resolve_links=False),
    )
    results = await run_qc_checks_for_draft(
        checks=checks,
        draft=draft,
        transcript_text=transcript,
        version=version,
        prodtrack_provider=prodtrack_provider,
        llm_provider=llm_provider,
    )
    return RunQCChecksResponse(results=results)


# -----------------------------------------------------------------------------
# Transcription endpoints
# -----------------------------------------------------------------------------


@app.post(
    "/sessions/{session_id}/transcription/bot",
    tags=["Transcription"],
    summary="Dispatch a bot for a DNA session",
    description=(
        "Start a transcription bot and bind the meeting to this DNA session. "
        "Segments route to the session's in-review playlist/version. Zoom "
        "requires `meeting_url`; a passcode is only honoured as the link's "
        "`pwd` parameter."
    ),
    response_model=BotSession,
    status_code=201,
    responses=error_responses(400, 404),
)
async def dispatch_session_bot(
    session_id: str,
    request: DispatchBotRequest,
    transcription_provider: TranscriptionProviderDep,
    storage_provider: StorageProviderDep,
    transcription_service: TranscriptionServiceDep,
    _: CurrentUserDep,
) -> BotSession:
    """Dispatch a transcription bot bound to a DNA session."""
    dna_session = await _require_dna_session(storage_provider, session_id)
    playlist_id = (
        request.playlist_id
        or dna_session.in_review_playlist_id
        or (dna_session.playlist_ids[0] if dna_session.playlist_ids else session_id)
    )
    try:
        bot_session = await transcription_provider.dispatch_bot(
            platform=request.platform,
            meeting_id=request.meeting_id,
            playlist_id=playlist_id,
            passcode=request.passcode,
            bot_name=request.bot_name,
            language=request.language,
            meeting_url=request.meeting_url,
        )

        updated = await storage_provider.update_session(
            session_id,
            {
                "meeting_id": request.meeting_id,
                "platform": request.platform.value,
                "vexa_meeting_id": bot_session.vexa_meeting_id,
                "meeting_mode": MeetingMode.VIDEO_CONFERENCE.value,
                "transcription_paused": False,
                "transcription_resumed_at": None,
            },
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Session not found")

        await transcription_service.subscribe_to_meeting(
            platform=request.platform.value,
            meeting_id=request.meeting_id,
            session_id=session_id,
        )

        event_publisher = get_event_publisher()
        await event_publisher.publish(
            EventType.BOT_STATUS_CHANGED,
            {
                "platform": request.platform.value,
                "meeting_id": request.meeting_id,
                "session_id": session_id,
                "playlist_id": playlist_id,
                "status": "joining",
                "vexa_meeting_id": bot_session.vexa_meeting_id,
            },
        )

        return bot_session
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete(
    "/sessions/{session_id}/transcription/bot",
    tags=["Transcription"],
    summary="Stop the transcription bot for a DNA session",
    description="Stop the bot for this session's meeting and clear meeting fields.",
    response_model=bool,
    responses=error_responses(400, 404),
)
async def stop_session_bot(
    session_id: str,
    transcription_provider: TranscriptionProviderDep,
    storage_provider: StorageProviderDep,
    _: CurrentUserDep,
) -> bool:
    """Stop a transcription bot bound to a DNA session."""
    dna_session = await _require_dna_session(storage_provider, session_id)
    if not dna_session.meeting_id or not dna_session.platform:
        raise HTTPException(
            status_code=400, detail="Session has no active transcription meeting"
        )
    platform = Platform(dna_session.platform)
    meeting_id = dna_session.meeting_id
    try:
        event_publisher = get_event_publisher()
        await event_publisher.publish(
            EventType.BOT_STATUS_CHANGED,
            {
                "platform": platform.value,
                "meeting_id": meeting_id,
                "session_id": session_id,
                "status": "stopping",
            },
        )
        stopped = await transcription_provider.stop_bot(platform, meeting_id)
        await storage_provider.update_session(
            session_id,
            {
                "meeting_id": None,
                "platform": None,
                "vexa_meeting_id": None,
            },
        )
        return stopped
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get(
    "/sessions/{session_id}/transcription/bot/status",
    tags=["Transcription"],
    summary="Get bot status for a DNA session",
    description="Get the current status of the transcription bot for this session.",
    response_model=BotStatus,
    responses=error_responses(400, 404),
)
async def get_session_bot_status(
    session_id: str,
    transcription_provider: TranscriptionProviderDep,
    storage_provider: StorageProviderDep,
    _: CurrentUserDep,
) -> BotStatus:
    """Get the status of a transcription bot for a DNA session."""
    dna_session = await _require_dna_session(storage_provider, session_id)
    if not dna_session.meeting_id or not dna_session.platform:
        raise HTTPException(
            status_code=400, detail="Session has no active transcription meeting"
        )
    try:
        return await transcription_provider.get_bot_status(
            Platform(dna_session.platform), dna_session.meeting_id
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get(
    "/transcription/transcript/{platform}/{meeting_id}",
    tags=["Transcription"],
    summary="Get transcript",
    description="Get the full transcript for a meeting.",
    response_model=Transcript,
    responses=error_responses(400),
)
async def get_transcript(
    platform: Platform,
    meeting_id: str,
    transcription_provider: TranscriptionProviderDep,
    _: CurrentUserDep,
) -> Transcript:
    """Get the transcript for a meeting."""
    try:
        return await transcription_provider.get_transcript(platform, meeting_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get(
    "/transcription/segments/{playlist_id}/{version_id}",
    tags=["Transcription"],
    summary="Get segments for a version",
    description="Get all stored transcript segments for a specific playlist version.",
    response_model=list[StoredSegment],
    responses=error_responses(400),
)
async def get_segments_for_version(
    playlist_id: str,
    version_id: str,
    storage_provider: StorageProviderDep,
    _: CurrentUserDep,
) -> list[StoredSegment]:
    """Get all transcript segments for a version."""
    try:
        return await storage_provider.get_segments_for_version(playlist_id, version_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def _segment_updated_payload(segment: StoredSegment) -> dict[str, Any]:
    return {
        "playlist_id": segment.playlist_id,
        "version_id": segment.version_id,
        "segment": segment.model_dump(mode="json", by_alias=True),
    }


@app.patch(
    "/transcription/segments/{playlist_id}/{version_id}/{segment_id}",
    tags=["Transcription"],
    summary="Edit a segment",
    description=(
        "Correct a stored segment's text and/or speaker. The transcriber's "
        "original is kept on the segment (`original`) "
        "so the edit can be reverted, and later refinements from the "
        "transcriber no longer overwrite the edited values. Editing a segment "
        "back to its original values reverts it. Emits `segment.updated`."
    ),
    response_model=StoredSegment,
    responses=error_responses(400, 404),
)
async def edit_segment(
    playlist_id: str,
    version_id: str,
    segment_id: str,
    edit: StoredSegmentEdit,
    storage_provider: StorageProviderDep,
    user_email: CurrentUserDep,
) -> StoredSegment:
    """Apply a user edit to a transcript segment."""
    text = edit.text.strip() if edit.text is not None else None
    speaker = edit.speaker.strip() if edit.speaker is not None else None
    if text is None and speaker is None:
        raise HTTPException(status_code=400, detail="Provide text and/or speaker")
    if text == "":
        raise HTTPException(status_code=400, detail="Segment text cannot be empty")
    if speaker == "":
        raise HTTPException(status_code=400, detail="Speaker cannot be empty")

    segment = await storage_provider.edit_segment(
        playlist_id=playlist_id,
        version_id=version_id,
        segment_id=segment_id,
        edited_by=user_email,
        text=text,
        speaker=speaker,
    )
    if segment is None:
        raise HTTPException(status_code=404, detail="Segment not found")
    await get_event_publisher().publish(
        EventType.SEGMENT_UPDATED, _segment_updated_payload(segment)
    )
    return segment


@app.post(
    "/transcription/segments/{playlist_id}/{version_id}/{segment_id}/revert",
    tags=["Transcription"],
    summary="Revert a segment to the original",
    description=(
        "Discard a user edit and restore the transcriber's text and speaker. "
        "A segment that was never edited is returned unchanged. Emits "
        "`segment.updated`."
    ),
    response_model=StoredSegment,
    responses=error_responses(404),
)
async def revert_segment(
    playlist_id: str,
    version_id: str,
    segment_id: str,
    storage_provider: StorageProviderDep,
    _: CurrentUserDep,
) -> StoredSegment:
    """Restore a transcript segment's original text and speaker."""
    segment = await storage_provider.revert_segment(
        playlist_id=playlist_id, version_id=version_id, segment_id=segment_id
    )
    if segment is None:
        raise HTTPException(status_code=404, detail="Segment not found")
    await get_event_publisher().publish(
        EventType.SEGMENT_UPDATED, _segment_updated_payload(segment)
    )
    return segment


@app.post(
    "/transcription/speaker-renames/{playlist_id}",
    tags=["Transcription"],
    summary="Rename a speaker everywhere",
    description=(
        "Rename a speaker on every stored segment the transcriber attributed "
        "to `original`, across all playlists of the session(s) this playlist "
        "belongs to, and save the rename on those sessions so segments still "
        "to come are renamed as they arrive. Matching is on the transcriber's "
        "original attribution, not the displayed name. Segments whose speaker "
        "a user set by hand, or that a user reverted, are left alone. "
        "Speakers already renamed to `original` (merged into it) follow it to "
        "the new name. Send `name` equal to `original` to remove the rule and "
        "restore the attribution. Emits `speakers.renamed`."
    ),
    response_model=SpeakerRenameResponse,
    responses=error_responses(400),
)
async def rename_speaker(
    playlist_id: str,
    request: SpeakerRenameRequest,
    storage_provider: StorageProviderDep,
    user_email: CurrentUserDep,
) -> SpeakerRenameResponse:
    """Apply a speaker rename to a session's segments, present and future."""
    original = request.original.strip()
    name = request.name.strip()
    if not original or not name:
        raise HTTPException(
            status_code=400, detail="Both original and name are required"
        )

    sessions = await storage_provider.get_sessions_containing_playlist(playlist_id)
    playlist_ids = {playlist_id}
    # Speakers merged into `original` ("Speaker 3" renamed to "Speaker 1")
    # follow it to its new name, so naming a merged speaker names all of it.
    followers: set[str] = set()
    for session in sessions:
        playlist_ids.update(session.playlist_ids)
        rules = [r for r in session.speaker_renames if r.original != original]
        if name != original:
            for rule in rules:
                if rule.name == original:
                    rule.name = name
                    followers.add(rule.original)
            rules.append(
                SpeakerRename(original=original, name=name, created_by=user_email)
            )
        await storage_provider.update_session(
            session.id, {"speaker_renames": [r.model_dump() for r in rules]}
        )

    covered = sorted(playlist_ids)
    updated = 0
    for source in [original, *sorted(followers)]:
        updated += await storage_provider.rename_speaker(
            playlist_ids=covered, original=source, name=name, edited_by=user_email
        )
        await get_event_publisher().publish(
            EventType.SPEAKERS_RENAMED,
            {"playlist_ids": covered, "original": source, "name": name},
        )
    return SpeakerRenameResponse(
        updated=updated, playlist_ids=covered, sessions=len(sessions)
    )


@app.get(
    "/transcription/languages",
    tags=["Transcription"],
    summary="List transcription languages",
    description=(
        "Languages the configured transcription provider can be asked to "
        "transcribe in, plus the default. Populates Settings → Transcription."
    ),
    response_model=TranscriptionLanguagesResponse,
    responses=error_responses(400),
)
async def get_transcription_languages(
    transcription_provider: TranscriptionProviderDep,
    _: CurrentUserDep,
) -> TranscriptionLanguagesResponse:
    """Get the languages offered by the transcription provider."""
    try:
        return await transcription_provider.get_transcription_languages()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get(
    "/transcription/capabilities",
    tags=["Transcription"],
    summary="Get transcription capabilities",
    description=(
        "Meeting modes this deployment can transcribe and the mode used for "
        "users who have not chosen one. Clients read this at runtime to decide "
        "which transcription controls to offer."
    ),
    response_model=TranscriptionCapabilitiesResponse,
)
async def get_transcription_capabilities_endpoint(
    _: CurrentUserDep,
) -> TranscriptionCapabilitiesResponse:
    """Report the meeting modes this deployment offers."""
    return get_transcription_capabilities()


# -----------------------------------------------------------------------------
# Extension transcription (browser extension inbound path)
# -----------------------------------------------------------------------------


def _extension_transcription_enabled() -> bool:
    """Whether the browser-extension transcription route is enabled."""
    return os.getenv("DNA_ENABLE_EXTENSION_TRANSCRIPTION", "false").lower() == "true"


def _extension_key_valid(key: Optional[str]) -> bool:
    """Validate the extension's shared key against ``DNA_EXTENSION_KEY``.

    The key ties a specific DNA deployment to its extension: the frontend hands
    it to the extension, which forwards it here. When ``DNA_EXTENSION_KEY`` is
    unset the gate is disabled (development / backward compatibility). The
    comparison is constant-time to avoid leaking the key via timing.
    """
    expected = os.getenv("DNA_EXTENSION_KEY")
    if not expected:
        return True
    return key is not None and hmac.compare_digest(key, expected)


def _authenticate_ws_token(token: Optional[str]) -> Optional[str]:
    """Validate a token for a WebSocket connection and return the user email.

    Mirrors ``get_current_user`` but for WebSockets, which cannot use the
    HTTPBearer/Depends flow. Returns ``None`` when authentication fails.
    """
    auth_provider = get_auth_provider_cached()
    auth_provider_type = os.getenv("AUTH_PROVIDER", "none")

    if auth_provider_type == "none":
        if token and auth_provider is not None:
            return auth_provider.get_user_email(token)
        return "anonymous@localhost"

    if not token or auth_provider is None:
        return None

    try:
        claims = auth_provider.validate_token(token)
        email = claims.get("email") if isinstance(claims, dict) else None
        return email or None
    except ValueError:
        return None


@app.get(
    "/transcription/extension/health",
    tags=["Transcription"],
    summary="Extension transcription handshake",
    description=(
        "Handshake/availability probe for the DNA browser extension. Returns "
        "404 when extension transcription is disabled."
    ),
    responses={
        200: {
            "description": "Extension transcription is enabled",
            "content": {
                "application/json": {"example": {"status": "ok", "enabled": True}}
            },
        },
        **error_responses(404),
    },
)
async def extension_transcription_health() -> dict:
    """Lightweight handshake so the extension/frontend can confirm the inbound
    transcription route is enabled on this backend."""
    if not _extension_transcription_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    return {"status": "ok", "enabled": True}


@app.websocket("/transcription/extension/ingest")
async def extension_transcription_ingest(websocket: WebSocket):
    """Inbound WebSocket for the DNA browser extension to stream transcripts.

    Frame shape (matches the Vexa passthrough envelope):
        {"type": "transcript", "playlist_id": int, "speaker": str|None,
         "confirmed": [...], "pending": [...], "ts": str}

    Confirmed segments are upserted to the playlist's in-review version and the
    same flat ``{type:"transcript", ...}`` envelope is broadcast to DNA ``/ws``
    clients, so the frontend behaves identically to the Vexa path.

    Handshakes: on connect the server sends ``{"type":"connected"}``; every
    transcript frame is acked with ``{"type":"ack","stored":n}``; ``ping`` is
    answered with ``pong``.

    Auth: bearer-equivalent token passed as the ``token`` query parameter, plus
    a shared ``key`` query parameter validated against ``DNA_EXTENSION_KEY``
    (when that env var is set). Gated by ``DNA_ENABLE_EXTENSION_TRANSCRIPTION``.
    """
    if not _extension_transcription_enabled():
        await websocket.close(code=1008, reason="extension transcription disabled")
        return

    if not _extension_key_valid(websocket.query_params.get("key")):
        await websocket.close(code=1008, reason="invalid extension key")
        return

    token = websocket.query_params.get("token")
    user_email = _authenticate_ws_token(token)
    if user_email is None:
        await websocket.close(code=1008, reason="unauthorized")
        return

    await websocket.accept()
    service = get_transcription_service()
    await websocket.send_json({"type": "connected", "user": user_email})

    try:
        while True:
            try:
                message = await websocket.receive_json()
            except WebSocketDisconnect:
                break
            except Exception:
                await websocket.send_json({"type": "error", "error": "invalid_json"})
                continue

            if not isinstance(message, dict):
                await websocket.send_json({"type": "error", "error": "invalid_message"})
                continue

            msg_type = message.get("type")
            if msg_type == "ping":
                await websocket.send_json({"type": "pong", "ts": message.get("ts")})
                continue

            if msg_type in ("transcript", None):
                try:
                    stored = await service.ingest_extension_transcript(message)
                    await websocket.send_json(
                        {"type": "ack", "stored": stored, "ts": message.get("ts")}
                    )
                except Exception as e:
                    logger.exception("Failed to ingest extension transcript")
                    await websocket.send_json({"type": "error", "error": str(e)})
                continue

            await websocket.send_json({"type": "error", "error": "unknown_type"})
    except WebSocketDisconnect:
        pass


# -----------------------------------------------------------------------------
# In-room transcription (microphone audio inbound path)
# -----------------------------------------------------------------------------


# A socket closed with one of these was closed on purpose (Stop, or the tab
# going away); anything else is a dropped connection.
_IN_ROOM_CLEAN_CLOSE_CODES = (1000, 1001)

# 16 kHz mono float32 is 64 kB/s; clients send ~100 ms chunks. Anything far
# larger is not this protocol.
_IN_ROOM_MAX_CHUNK_BYTES = 256 * 1024
_IN_ROOM_START_TIMEOUT_SECONDS = 10.0
_IN_ROOM_SAMPLE_RATE = 16000
_IN_ROOM_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}$")


@app.websocket("/ws/sessions/{session_id}/audio")
async def in_room_audio_ingest(websocket: WebSocket, session_id: str):
    """Inbound WebSocket for in-room microphone audio.

    Any client can stream to it: the web app today, a desktop app or review
    tool plugin later. Protocol:

    1. Connect with the bearer-equivalent ``token`` query parameter.
    2. Send ``{"type": "start", "language": "en"}`` as text. ``language`` is an
       ISO 639-1 code; omit it or send ``""`` to auto-detect.
    3. Wait for ``{"type": "ready"}``. The first start after the transcription
       server restarts can take a while because it loads its model.
    4. Send audio as binary frames: 16 kHz mono little-endian float32 PCM,
       about 100 ms per frame.
    5. Send ``{"type": "stop"}`` (or just close) to finish.

    ``ready`` carries a ``recording_id``. If the connection drops without a
    stop, the recording is held for a while: reconnect and send the start
    message with ``"resume": "<recording_id>"`` to carry on with it, speakers
    included. ``ready`` then has ``"resumed": true``. If the recording is no
    longer held, a new one starts instead.

    The server may also send ``{"type": "transcriber", "status":
    "reconnecting" | "ready"}``, ``{"type": "stopped", "reason":
    "superseded"}`` when another client starts recording the same session, and
    ``{"type": "error", "error": "..."}`` before closing. Transcript text is
    not returned here: it is stored against the session's in-review version
    and broadcast on ``/ws`` like any other transcript.

    Gated by ``DNA_ENABLE_IN_ROOM_TRANSCRIPTION``.
    """
    if not in_room_transcription_enabled():
        await websocket.close(code=1008, reason="in-room transcription disabled")
        return

    user_email = _authenticate_ws_token(websocket.query_params.get("token"))
    if user_email is None:
        await websocket.close(code=1008, reason="unauthorized")
        return

    storage = get_storage_provider_cached()
    dna_session = await storage.get_session(session_id)
    if dna_session is None:
        await websocket.close(code=1008, reason="session not found")
        return

    await websocket.accept()

    try:
        start = await asyncio.wait_for(
            websocket.receive_json(), timeout=_IN_ROOM_START_TIMEOUT_SECONDS
        )
    except Exception:
        await send_to_client(
            websocket, {"type": "error", "error": "Expected a start message."}
        )
        await websocket.close(code=1003)
        return
    if not isinstance(start, dict) or start.get("type") != "start":
        await send_to_client(
            websocket, {"type": "error", "error": "Expected a start message."}
        )
        await websocket.close(code=1003)
        return
    if start.get("sample_rate", _IN_ROOM_SAMPLE_RATE) != _IN_ROOM_SAMPLE_RATE:
        await send_to_client(
            websocket,
            {"type": "error", "error": "Audio must be 16 kHz mono float32."},
        )
        await websocket.close(code=1003)
        return
    language = start.get("language") or None
    if language is not None and not (
        isinstance(language, str) and _IN_ROOM_LANGUAGE_RE.match(language)
    ):
        language = None

    # The recording itself (which can outlive this socket) belongs to the
    # transcription service; this handler only moves messages.
    recordings = get_transcription_service().recordings
    recording, resumed = await recordings.open(
        session_id,
        websocket,
        project_id=dna_session.project_id,
        language=language,
        resume_id=start.get("resume"),
    )

    stopped = False
    try:
        if not resumed:
            try:
                await recordings.start(recording)
            except AudioStreamError as e:
                await send_to_client(websocket, {"type": "error", "error": str(e)})
                await websocket.close(code=1011)
                return
        logger.info(
            "In-room recording %s: session=%s user=%s",
            "resumed" if resumed else "started",
            session_id,
            user_email,
        )
        ready: dict[str, Any] = {"type": "ready", "recording_id": recording.id}
        if resumed:
            ready["resumed"] = True
        await websocket.send_json(ready)

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                stopped = message.get("code") in _IN_ROOM_CLEAN_CLOSE_CODES
                break
            chunk = message.get("bytes")
            if chunk is not None:
                # Whole float32 samples only; a torn frame would shift every
                # sample after it.
                if 0 < len(chunk) <= _IN_ROOM_MAX_CHUNK_BYTES and len(chunk) % 4 == 0:
                    recording.stream.feed(chunk)
                    # Also the sound of a recording that asked for it.
                    live_audio.feed(session_id, chunk)
                continue
            text = message.get("text")
            if text is None:
                continue
            try:
                control = json.loads(text)
            except ValueError:
                continue
            if not isinstance(control, dict):
                continue
            if control.get("type") == "stop":
                stopped = True
                break
            if control.get("type") == "ping":
                await send_to_client(
                    websocket, {"type": "pong", "ts": control.get("ts")}
                )
    except (WebSocketDisconnect, RuntimeError):
        # RuntimeError: receive() after the socket was closed elsewhere.
        pass
    finally:
        await recordings.detach(recording, websocket, stopped)
        try:
            await websocket.close(code=1000)
        except Exception:
            pass


@app.websocket("/ws/sessions/{session_id}/recorder")
async def recorder_control(websocket: WebSocket, session_id: str):
    """WebSocket a sender holds open so DNA can start and stop its recording.

    For a sender that makes recordings on the review machine, such as the RV
    package, when the person running the recording is somewhere else.
    Protocol:

    1. Connect with the bearer-equivalent ``token`` query parameter, and
       optionally ``source`` (e.g. ``rv``). The server sends
       ``{"type": "ready"}``. The session now has a recorder, and
       ``recording.recorder_changed`` is broadcast on ``/ws``.
    2. The server sends ``{"type": "start" | "stop", "request_id": "...",
       "requested_by": "<email>"}`` when someone asks for it. A stop that is
       a pause carries ``"reason": "pause"``, and the start after it
       ``"reason": "resume"``; both are otherwise an ordinary stop and start.
       A start carries ``"audio": "recorder"`` or ``"live"``. For ``live``,
       record only the picture and create the recording with
       ``"live_audio": true``: DNA supplies the sound.
    3. Answer with ``{"type": "result", "request_id": "...", "ok": true}``, or
       ``"ok": false`` with an ``"error"`` to show the person who asked.
       Start and stop the recording through the usual recording routes.

    At any time the sender may report what it is doing with ``{"type":
    "status", "phase": "idle" | "starting" | "recording" | "saving" |
    "uploading", "progress": <0-100 while uploading>, "microphone": "<words
    to show>"}``. It is passed on in ``recording.recorder_changed``.

    A session has one recorder. When another connects, this one is sent
    ``{"type": "replaced"}`` and closed. ``{"type": "ping"}`` is answered
    with ``pong``.

    Gated by ``DNA_ENABLE_AV_RECORDING``.
    """
    if not av_recording_enabled():
        await websocket.close(code=1008, reason="recording disabled")
        return
    user_email = _authenticate_ws_token(websocket.query_params.get("token"))
    if user_email is None:
        await websocket.close(code=1008, reason="unauthorized")
        return
    storage = get_storage_provider_cached()
    if await storage.get_session(session_id) is None:
        await websocket.close(code=1008, reason="session not found")
        return

    await websocket.accept()
    registry = get_recorder_registry()
    source = (websocket.query_params.get("source") or "").strip()[:40] or None
    recorder = await registry.connect(session_id, websocket, user_email, source)
    try:
        await websocket.send_json({"type": "ready"})
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            text = message.get("text")
            if text is None:
                continue
            try:
                control = json.loads(text)
            except ValueError:
                continue
            if not isinstance(control, dict):
                continue
            if control.get("type") == "result":
                registry.resolve(recorder, control)
            elif control.get("type") == "status":
                await registry.update_status(recorder, control)
            elif control.get("type") == "ping":
                await send_to_client(
                    websocket, {"type": "pong", "ts": control.get("ts")}
                )
    except (WebSocketDisconnect, RuntimeError):
        # RuntimeError: receive() after the socket was closed elsewhere.
        pass
    finally:
        await registry.disconnect(recorder)
        try:
            await websocket.close(code=1000)
        except Exception:
            pass


# -----------------------------------------------------------------------------
# LLM endpoints
# -----------------------------------------------------------------------------


@app.get(
    "/models",
    tags=["LLM"],
    summary="Get available LLM models",
    description="Returns the list of models available from the active LLM provider.",
    responses={
        200: {
            "description": "Models offered by the configured provider",
            "content": {
                "application/json": {
                    "example": {
                        "provider": "openai",
                        "models": ["gpt-4o-mini", "gpt-4o"],
                        "default": "gpt-4o-mini",
                    }
                }
            },
        }
    },
)
async def get_available_models(
    llm_provider: LLMProviderDep,
    _: CurrentUserDep,
) -> dict:
    """Get available models from the active LLM provider."""
    return await llm_provider.get_available_models()


def _build_full_prompt(
    prompt: str,
    transcript: str,
    context: str,
    existing_notes: str,
    additional_instructions: str | None = None,
    glossary_global: str = "",
    glossary_project: str = "",
) -> str:
    """Build the full prompt with template values substituted."""
    result = prompt
    result = result.replace("{{ transcript }}", transcript)
    result = result.replace("{{transcript}}", transcript)
    result = result.replace("{{ context }}", context)
    result = result.replace("{{context}}", context)
    result = result.replace("{{ notes }}", existing_notes)
    result = result.replace("{{notes}}", existing_notes)
    result = inject_glossaries(result, glossary_global, glossary_project)
    if additional_instructions:
        result += f"\n\nAdditional Instructions: {additional_instructions}"
    return result


@app.post(
    "/generate-note",
    tags=["LLM"],
    summary="Generate an AI note suggestion",
    description=(
        "Generate a note suggestion using AI based on transcript and version "
        "context. Uses the owner's saved note prompt (or the server default), "
        "the stored transcript segments for the version, the version's context "
        "from the tracking provider, the global and project glossaries, and "
        "the owner's current draft as the starting point."
    ),
    response_model=GenerateNoteResponse,
    responses=error_responses(400),
)
async def generate_note(
    request: GenerateNoteRequest,
    storage_provider: StorageProviderDep,
    prodtrack_provider: ProdtrackProviderDep,
    llm_provider: LLMProviderDep,
    _: CurrentUserDep,
) -> GenerateNoteResponse:
    """Generate an AI-powered note suggestion."""
    try:
        user_settings = await storage_provider.get_user_settings(request.user_email)
        prompt = (
            user_settings.note_prompt
            if user_settings and user_settings.note_prompt
            else get_default_note_prompt()
        )
        # Global glossary is the shared, repo-sourced file (read-only at runtime).
        glossary_global = get_default_glossary_global()

        segments = await storage_provider.get_segments_for_version(
            request.playlist_id, request.version_id
        )
        transcript = TranscriptionProviderBase.build_transcript_text(segments)

        version = cast(
            Version,
            prodtrack_provider.get_entity(
                "version", request.version_id, resolve_links=False
            ),
        )
        context = ProdtrackProviderBase.build_version_context(version)

        # Project glossary is production-specific: look it up by the version's
        # ShotGrid project id. Version.project is a dict {type, id, name}.
        project_ref = getattr(version, "project", None)
        project_id = project_ref.get("id") if isinstance(project_ref, dict) else None
        project_glossary = (
            await storage_provider.get_project_glossary(project_id)
            if project_id is not None
            else None
        )
        glossary_project = project_glossary.content if project_glossary else ""

        draft_note = await storage_provider.get_draft_note(
            request.user_email, request.playlist_id, request.version_id
        )
        existing_notes = draft_note.content if draft_note else ""

        full_prompt = _build_full_prompt(
            prompt,
            transcript,
            context,
            existing_notes,
            request.additional_instructions,
            glossary_global,
            glossary_project,
        )

        model_override = request.model
        if not model_override and user_settings:
            model_override = user_settings.preferred_model or None

        suggestion = await llm_provider.generate_note(
            prompt=prompt,
            transcript=transcript,
            context=context,
            existing_notes=existing_notes,
            additional_instructions=request.additional_instructions,
            model=model_override,
            glossary_global=glossary_global,
            glossary_project=glossary_project,
        )

        return GenerateNoteResponse(
            suggestion=suggestion,
            prompt=full_prompt,
            context=context,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
