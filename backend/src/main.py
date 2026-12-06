"""FastAPI application entry point."""

import asyncio
import functools
import hmac
import json
import logging
import os
import shutil
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Iterator, Optional, cast

from auth_helpers import (
    CurrentUserDep,
    SelfUserDep,
    auth_enabled,
    authenticate_ws_principal,
    authenticate_ws_token,
    get_auth_provider_cached,
)
from auth_helpers import router as auth_router
from auth_helpers import with_auth
from deployment_checks import check_auth_settings
from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from shotgun_api3 import Fault as SGFault

from dna.auth.email import emails_match
from dna.auth.ttl_cache import TTLCache
from dna.auth_providers.auth_provider_base import AuthPrincipal, auth_provider_name
from dna.cors_settings import get_cors_middleware_kwargs
from dna.events import EventType, get_event_publisher
from dna.glossary_config import (
    get_default_glossary_global,
    inject_glossaries,
)
from dna.llm_providers.llm_provider_base import LLMProviderBase, get_llm_provider
from dna.models import (
    SCRATCH_VERSION_ID,
    AddVersionToPlaylistRequest,
    Asset,
    BotSession,
    BotStatus,
    CreateNoteRequest,
    CreatePlaylistRequest,
    DispatchBotRequest,
    DraftNote,
    DraftNoteUpdate,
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
    Shot,
    StatusOption,
    StoredSegment,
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
from dna.models.draft_note import is_attachment_id
from dna.models.entity import ENTITY_MODELS, EntityBase
from dna.models.transcription import DEFAULT_TRANSCRIPTION_LANGUAGE
from dna.note_prompt_config import get_default_note_prompt
from dna.openapi_schema import error_responses, install_openapi_extras
from dna.prodtrack_providers.prodtrack_provider_base import (
    ProdtrackAuthError,
    ProdtrackPermissionError,
    ProdtrackProviderBase,
    ProdtrackUnavailableError,
    UserScopedProviderPool,
    get_prodtrack_provider,
)
from dna.prodtrack_providers.shotgrid import classify_sg_fault
from dna.qc.qc_runner import run_qc_checks_for_draft
from dna.storage_providers.storage_provider_base import (
    StorageProviderBase,
    get_storage_provider,
)
from dna.transcription_providers.transcription_provider_base import (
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

### Authentication
Send `Authorization: Bearer <token>` and `X-User-Id: <email>` on every
request except public probes and `/auth/login` / `/auth/refresh`. The
configured `AUTH_PROVIDER` validates the token and requires the identity
header to match the token principal. Errors are `{"detail": "..."}`.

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
            "linked meeting, and transcription flags."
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
app.include_router(auth_router)

app.add_middleware(CORSMiddleware, **get_cors_middleware_kwargs())


# -----------------------------------------------------------------------------
# Production tracker errors: map refusals and outages to 401, 403 and 503
# -----------------------------------------------------------------------------


@app.exception_handler(SGFault)
async def _handle_shotgrid_fault(request: Request, exc: SGFault):
    """Answer a raw ShotGrid Fault with 401, 403 or 503."""
    classified = classify_sg_fault(exc)
    if isinstance(classified, ProdtrackPermissionError):
        return await _handle_prodtrack_permission_error(request, classified)
    if isinstance(classified, ProdtrackAuthError):
        return await _handle_prodtrack_auth_error(request, classified)
    logger.warning("ShotGrid fault: %s", exc)
    return await _handle_prodtrack_unavailable(request, classified)


@app.exception_handler(ProdtrackPermissionError)
async def _handle_prodtrack_permission_error(
    _request: Request, exc: ProdtrackPermissionError
):
    """The tracker denied the user access to the resource: 403."""
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(ProdtrackAuthError)
async def _handle_prodtrack_auth_error(_request: Request, exc: ProdtrackAuthError):
    """The tracker rejected the user, e.g. deactivated: 401."""
    return JSONResponse(
        status_code=401,
        content={"detail": str(exc)},
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.exception_handler(ProdtrackUnavailableError)
async def _handle_prodtrack_unavailable(
    _request: Request, exc: ProdtrackUnavailableError
):
    """The tracker errored or could not be reached: 503."""
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# Security headers middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Behind a TLS-terminating proxy the scheme is in X-Forwarded-Proto.
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0]
    if request.url.scheme == "https" or forwarded_proto.strip() == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    return response


# -----------------------------------------------------------------------------
# Dependencies
# -----------------------------------------------------------------------------


@lru_cache
def get_prodtrack_provider_cached() -> ProdtrackProviderBase:
    """Script-account provider, for background work and public data only."""
    return get_prodtrack_provider()


def user_scoped_prodtrack_enabled() -> bool:
    """Whether requests run in ShotGrid as the signed-in user (sudo_as_login).

    Only ShotGrid sign-in yields a ShotGrid login; other providers keep the
    script account.
    """
    return (
        auth_provider_name() == "shotgrid"
        and os.getenv("PRODTRACK_PROVIDER", "shotgrid") == "shotgrid"
    )


@lru_cache
def get_user_provider_pool() -> UserScopedProviderPool:
    """Pool of providers acting as individual users."""
    return UserScopedProviderPool(
        lambda login: get_prodtrack_provider(sudo_login=login)
    )


def get_request_prodtrack_provider(
    current_user: CurrentUserDep,
    script_provider: Annotated[
        ProdtrackProviderBase, Depends(get_prodtrack_provider_cached)
    ],
) -> Iterator[ProdtrackProviderBase]:
    """Provider for this request, acting as the signed-in user."""
    if not user_scoped_prodtrack_enabled():
        yield script_provider
        return
    _require_login(current_user)
    with get_user_provider_pool().acquire(current_user.login) as provider:
        yield provider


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


ProdtrackProviderDep = Annotated[
    ProdtrackProviderBase, Depends(get_request_prodtrack_provider)
]

# For public data only, such as the site's version status list.
ScriptProdtrackProviderDep = Annotated[
    ProdtrackProviderBase, Depends(get_prodtrack_provider_cached)
]


StorageProviderDep = Annotated[
    StorageProviderBase, Depends(get_storage_provider_cached)
]

TranscriptionProviderDep = Annotated[
    TranscriptionProviderBase, Depends(get_transcription_provider_cached)
]

LLMProviderDep = Annotated[LLMProviderBase, Depends(get_llm_provider_cached)]


@lru_cache
def get_transcription_service_cached() -> TranscriptionService:
    """Get or create the transcription service singleton."""
    return get_transcription_service()


TranscriptionServiceDep = Annotated[
    TranscriptionService, Depends(get_transcription_service_cached)
]


# -----------------------------------------------------------------------------
# Access control
# -----------------------------------------------------------------------------


def _require_login(current_user: AuthPrincipal) -> None:
    """401 when the session has no ShotGrid login to act as."""
    if not current_user.login:
        raise HTTPException(
            status_code=401,
            detail="No ShotGrid login for this session. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )


@lru_cache
def get_access_cache() -> TTLCache[bool]:
    """Recent successful access checks, keyed by (login, type, id)."""
    return TTLCache(
        ttl_seconds=float(os.getenv("ACCESS_CHECK_CACHE_SECONDS", "60")),
        max_entries=int(os.getenv("ACCESS_CHECK_CACHE_MAX_ENTRIES", "50000")),
    )


def _require_entity_access(
    current_user: AuthPrincipal, entity_type: str, entity_id: str
) -> None:
    """403 unless the user can see the entity in ShotGrid.

    Guards DNA's own data, which is keyed by ShotGrid ids but not protected
    by ShotGrid. The lookup runs as the user, so ShotGrid's permissions decide.
    """
    if not user_scoped_prodtrack_enabled():
        return
    _require_login(current_user)
    key = (current_user.login, entity_type, str(entity_id))
    cache = get_access_cache()
    if cache.get(key):
        return
    with get_user_provider_pool().acquire(current_user.login) as provider:
        try:
            provider.get_entity(entity_type, entity_id, resolve_links=False)
        except ValueError as e:
            raise HTTPException(
                status_code=403,
                detail=f"You don't have access to this {entity_type}.",
            ) from e
    cache.put(key, True)


async def _require_meeting_access(
    current_user: AuthPrincipal,
    meeting_id: str,
    storage: StorageProviderBase,
) -> Optional[str]:
    """Check access through the playlist that dispatched the meeting's bot.

    Returns that playlist's id, or None when no playlist is known and access
    is not scoped per user.
    """
    metadata = await storage.get_playlist_metadata_by_meeting_id(meeting_id)
    playlist_id = None if metadata is None else str(metadata.playlist_id)
    if user_scoped_prodtrack_enabled():
        if playlist_id is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        await _require_playlist_access_async(current_user, playlist_id)
    return playlist_id


async def _require_playlist_access_async(
    current_user: AuthPrincipal, playlist_id: str
) -> None:
    """:func:`_require_entity_access` for a playlist, off the event loop."""
    await run_in_threadpool(
        _require_entity_access, current_user, "playlist", playlist_id
    )


def require_playlist_access(playlist_id: str, current_user: CurrentUserDep) -> None:
    """403 unless the signed-in user can see the playlist in the tracker."""
    _require_entity_access(current_user, "playlist", playlist_id)


def require_project_access(project_id: str, current_user: CurrentUserDep) -> None:
    """403 unless the signed-in user can see the project in the tracker."""
    _require_entity_access(current_user, "project", project_id)


# -----------------------------------------------------------------------------
# Lifecycle events
# -----------------------------------------------------------------------------


# Results of the startup checks, reported by GET /health.
_startup_checks: dict[str, bool] = {}


def _verify_shotgrid_script_credentials() -> bool:
    """Whether the ShotGrid script account can sign in.

    Returns False instead of raising, so a ShotGrid outage during a deploy
    does not crash-loop the service.
    """
    try:
        from dna.prodtrack_providers.shotgrid import ShotgridProvider

        ShotgridProvider().sg.find_one("HumanUser", [], ["id"])
    except Exception as exc:
        logger.critical(
            "ShotGrid script credentials failed verification (%s). Check "
            "SHOTGRID_URL, SHOTGRID_SCRIPT_NAME and SHOTGRID_API_KEY.",
            type(exc).__name__,
        )
        return False
    logger.info("ShotGrid script credentials verified.")
    return True


async def _run_startup_checks() -> None:
    if os.getenv("PRODTRACK_PROVIDER", "shotgrid") != "shotgrid":
        return
    try:
        _startup_checks["shotgrid"] = await asyncio.wait_for(
            asyncio.to_thread(_verify_shotgrid_script_credentials),
            timeout=float(os.getenv("SG_STARTUP_CHECK_TIMEOUT", "10")),
        )
    except asyncio.TimeoutError:
        logger.critical("ShotGrid script credential check timed out.")
        _startup_checks["shotgrid"] = False


@app.on_event("startup")
async def startup_event():
    """Initialize services on startup."""
    check_auth_settings(extension_transcription=_extension_transcription_enabled())
    await _run_startup_checks()
    service = get_transcription_service()
    await service.init_providers()
    storage = service.storage_provider
    ensure_indexes = getattr(storage, "ensure_indexes", None)
    if callable(ensure_indexes):
        await ensure_indexes()
    await service.resubscribe_to_active_meetings()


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
    description=(
        "Check if the API is running and can serve: reports `shotgrid` "
        "(the startup check of the script account) when ShotGrid is the "
        "tracking provider, and answers 503 while any check fails."
    ),
    response_description="Health status of the API",
)
async def health(response: Response):
    """Readiness probe for monitoring and load balancers."""
    checks = dict(_startup_checks)
    healthy = all(checks.values())
    if not healthy:
        response.status_code = 503
    return {"status": "healthy" if healthy else "degraded", **checks}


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


def _attachment_dir(attachment_id: str) -> Path:
    """Directory of a staged attachment; 404 unless the id is a UUID."""
    if not is_attachment_id(attachment_id):
        raise HTTPException(status_code=404, detail="Attachment not found")
    return ATTACHMENT_STORE_DIR / attachment_id


def _attachment_owner_path(attachment_id: str) -> Path:
    """File naming who staged an attachment.

    It sits beside the attachment's directory, not in it, so no client-chosen
    file name can overwrite it.
    """
    return ATTACHMENT_STORE_DIR / f"{attachment_id}.owner"


def _owns_attachment(attachment_id: str, email: str) -> bool:
    """Whether ``email`` staged the attachment. Unowned files belong to no one."""
    if not is_attachment_id(attachment_id):
        return False
    try:
        owner = _attachment_owner_path(attachment_id).read_text(encoding="utf-8")
    except OSError:
        return False
    return emails_match(owner, email)


def _own_attachment_dir(attachment_id: str, current_user: AuthPrincipal) -> Path:
    """Directory of the caller's own staged attachment.

    Anyone else's is a 404, so its existence is not revealed.
    """
    attachment_dir = _attachment_dir(attachment_id)
    if not attachment_dir.exists() or not _owns_attachment(
        attachment_id, current_user.email
    ):
        raise HTTPException(status_code=404, detail="Attachment not found")
    return attachment_dir


def _discard_attachment(attachment_id: str) -> None:
    """Remove a staged attachment and its owner record."""
    shutil.rmtree(_attachment_dir(attachment_id), ignore_errors=True)
    _attachment_owner_path(attachment_id).unlink(missing_ok=True)


@app.post(
    "/api/attachments",
    tags=["Attachments"],
    summary="Stage a file for a note",
    description=(
        "Store an uploaded file on the backend and return an attachment ID. "
        "Put the ID in a draft note's `attachment_ids`; publishing the note "
        "uploads the file to the tracking provider and removes the staged copy. "
        "Only the user who staged a file can read or delete it, and publishing "
        "attaches it only to that user's own draft."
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
@with_auth
async def upload_attachment(
    current_user: CurrentUserDep,
    file: UploadFile = File(...),
) -> dict:
    """Save an uploaded file for the caller and return its attachment ID."""
    attachment_id = str(uuid.uuid4())
    dest_dir = ATTACHMENT_STORE_DIR / attachment_id
    dest_dir.mkdir(parents=True)
    # Keep only the final name component: a client-supplied name such as
    # "../../x" must not write outside this attachment's directory.
    filename = Path(file.filename or "").name
    if filename in ("", ".", ".."):
        filename = "attachment"
    dest_path = dest_dir / filename
    try:
        _attachment_owner_path(attachment_id).write_text(
            current_user.email, encoding="utf-8"
        )
        with dest_path.open("wb") as f:
            shutil.copyfileobj(file.file, f)
    except OSError:
        # Do not leave a half-written upload behind (e.g. a full disk).
        _discard_attachment(attachment_id)
        raise
    return {"id": attachment_id, "filename": filename}


@app.get(
    "/api/attachments/{attachment_id}",
    tags=["Attachments"],
    summary="Retrieve a staged attachment",
    description="Return a file the caller staged. Another user's attachment is a 404.",
    response_class=FileResponse,
    responses=error_responses(404),
)
@with_auth
async def get_attachment(
    attachment_id: str, current_user: CurrentUserDep
) -> FileResponse:
    """Return the image file of the caller's staged attachment."""
    attachment_dir = _own_attachment_dir(attachment_id, current_user)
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
    description="Delete a file the caller staged. Another user's attachment is a 404.",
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
@with_auth
async def delete_attachment(attachment_id: str, current_user: CurrentUserDep) -> dict:
    """Delete the caller's staged attachment."""
    _own_attachment_dir(attachment_id, current_user)
    _discard_attachment(attachment_id)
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


WS_AUTH_TIMEOUT_SECONDS = 10


async def _authenticate_ws_first_message(
    websocket: WebSocket,
) -> Optional[AuthPrincipal]:
    """Read ``{"type": "auth", "token": ...}`` and return the token's user."""
    try:
        raw = await asyncio.wait_for(
            websocket.receive_text(), timeout=WS_AUTH_TIMEOUT_SECONDS
        )
        message = json.loads(raw)
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
        return None
    if not isinstance(message, dict) or message.get("type") != "auth":
        return None
    token = message.get("token")
    if not isinstance(token, str) or not token:
        return None
    return await run_in_threadpool(authenticate_ws_principal, token)


async def _can_see_playlist(principal: AuthPrincipal, playlist_id: str) -> bool:
    try:
        await _require_playlist_access_async(principal, playlist_id)
    except HTTPException:
        return False
    return True


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time event streaming.

    Clients connect to this endpoint to receive real-time events such as:
    - transcript: Raw Vexa-shaped transcript ticks (flat envelope with
      `speaker`, `confirmed`, `pending`, `playlist_id`, `version_id`, `ts`).
      Consumed by the frontend `TranscriptManager`.
    - bot.status_changed: Bot status updates
    - transcription.completed / transcription.error: Transcription lifecycle events
    - playlist.in_review_changed: In-review version or its pin state changed

    Most events use `{"type": "event.type", "payload": {...}}`. The
    `transcript` event is flat — the whole message IS the payload so it can
    be fed to `TranscriptManager.handleMessage()` without reshaping.
    """
    event_publisher = get_event_publisher()
    ws_manager = event_publisher.ws_manager

    await websocket.accept()
    can_see_playlist = None
    if auth_enabled():
        # The token comes in the first message: a URL would end up in logs.
        principal = await _authenticate_ws_first_message(websocket)
        if principal is None:
            await websocket.close(code=1008, reason="unauthorized")
            return
        can_see_playlist = functools.partial(_can_see_playlist, principal)

    await ws_manager.connect(websocket, accept=False, can_see_playlist=can_see_playlist)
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
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/playlist/{playlist_id}",
    dependencies=[Depends(require_playlist_access)],
    tags=["Playlists"],
    summary="Get a playlist by ID",
    description="Retrieve playlist information including linked versions.",
    response_model=Playlist,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/shot/{shot_id}",
    tags=["Shots"],
    summary="Get a shot by ID",
    description="Retrieve shot information from the production tracking system.",
    response_model=Shot,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/asset/{asset_id}",
    tags=["Assets"],
    summary="Get an asset by ID",
    description="Retrieve asset information from the production tracking system.",
    response_model=Asset,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/task/{task_id}",
    tags=["Tasks"],
    summary="Get a task by ID",
    description="Retrieve task information from the production tracking system.",
    response_model=Task,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/note/{note_id}",
    tags=["Notes"],
    summary="Get a note by ID",
    description="Retrieve note information from the production tracking system.",
    response_model=Note,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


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
@with_auth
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
        raise HTTPException(status_code=400, detail=str(e))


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
@with_auth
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
        raise HTTPException(status_code=501, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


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
    if not any(isinstance(l, Playlist) and l.id == playlist_id for l in links):
        links.append(_create_stub_entity("Playlist", playlist_id))

    version = prodtrack.get_entity("version", note.version_id, resolve_links=False)
    if version and version.entity:
        if not any(
            l.id == version.entity.id and l.type == version.entity.type for l in links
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
@with_auth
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
        raise HTTPException(status_code=400, detail=str(e))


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
@with_auth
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
        raise HTTPException(status_code=400, detail=str(e))


@app.post(
    "/search",
    tags=["Entities"],
    summary="Search entities across multiple types",
    description="Unified search endpoint for @mentions and entity linking.",
    response_model=dict[str, list[SearchResult]],
    responses=error_responses(400),
)
@with_auth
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
        raise HTTPException(status_code=400, detail=str(e))


@app.get(
    "/version-statuses",
    tags=["Versions"],
    summary="Get valid version statuses",
    description="Get valid status options for versions from the production tracking system.",
    response_model=list[StatusOption],
    responses=error_responses(400),
)
async def get_version_statuses(
    provider: ScriptProdtrackProviderDep,
    project_id: Optional[str] = None,
) -> list[StatusOption]:
    """Get valid status options for versions."""
    try:
        statuses = provider.get_version_statuses(project_id)
        return [StatusOption(**s) for s in statuses]
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.patch(
    "/versions/{version_id}/status",
    tags=["Versions"],
    summary="Update a version's status",
    description="Set the status of a version in the production tracking system.",
    response_model=UpdateVersionStatusResponse,
    responses=error_responses(400, 502),
)
@with_auth
async def update_version_status(
    version_id: str,
    request: UpdateVersionStatusRequest,
    provider: ProdtrackProviderDep,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> UpdateVersionStatusResponse:
    """Update the status of a version without publishing a note."""
    if request.playlist_id is not None:
        await _require_playlist_access_async(current_user, request.playlist_id)
    try:
        success = provider.update_version_status(version_id, request.status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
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
@with_auth
async def get_user_by_email(
    user_email: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> User:
    """Get a user by their email address."""
    try:
        return provider.get_user_by_email(user_email)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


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
    responses=error_responses(403, 404),
)
@with_auth
async def get_projects_for_user(
    user_email: str, provider: ProdtrackProviderDep, _: SelfUserDep
) -> list[Project]:
    """Get projects for a user by their email address."""
    try:
        return provider.get_projects_for_user(user_email)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/projects/{project_id}/playlists",
    dependencies=[Depends(require_project_access)],
    tags=["Playlists"],
    summary="Get playlists for a project",
    description="Retrieve all playlists for the specified project.",
    response_model=list[Playlist],
    responses=error_responses(404),
)
@with_auth
async def get_playlists_for_project(
    project_id: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[Playlist]:
    """Get playlists for a project."""
    try:
        return provider.get_playlists_for_project(project_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post(
    "/projects/{project_id}/playlists",
    dependencies=[Depends(require_project_access)],
    tags=["Playlists"],
    summary="Create a playlist",
    description="Create a new playlist in the production tracking system.",
    response_model=Playlist,
    responses=error_responses(400, 404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.get(
    "/projects/{project_id}/glossary",
    dependencies=[Depends(require_project_access)],
    tags=["Project Glossary"],
    summary="Get a project's glossary",
    description=(
        "Retrieve the production-specific glossary for a project. Returns an "
        "empty glossary when none has been saved yet."
    ),
    response_model=ProjectGlossary,
)
@with_auth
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
    dependencies=[Depends(require_project_access)],
    tags=["Project Glossary"],
    summary="Create or update a project's glossary",
    description="Save the production-specific glossary for a project.",
    response_model=ProjectGlossary,
)
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
    tags=["Versions"],
    summary="Get versions for a playlist",
    description="Retrieve all versions in the specified playlist.",
    response_model=list[Version],
    responses=error_responses(404),
)
@with_auth
async def get_versions_for_playlist(
    playlist_id: str, provider: ProdtrackProviderDep, _: CurrentUserDep
) -> list[Version]:
    """Get versions for a playlist."""
    try:
        return provider.get_versions_for_playlist(playlist_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post(
    "/playlists/{playlist_id}/versions",
    dependencies=[Depends(require_playlist_access)],
    tags=["Playlists"],
    summary="Add a version to a playlist",
    description="Add an existing version to a playlist.",
    response_model=Version,
    responses=error_responses(404),
)
@with_auth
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
        raise HTTPException(status_code=404, detail=str(e))


@app.post(
    "/playlists/{playlist_id}/publish-notes",
    dependencies=[Depends(require_playlist_access)],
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
@with_auth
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
    for key, notes in notes_by_key.items():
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

    def _upload_attachments(
        sg_note_id: str, attachment_ids: list[str], author_email: str
    ) -> None:
        """Upload the author's staged files to a ShotGrid note and remove them."""
        for attachment_id in attachment_ids:
            # The draft is visible to the playlist, so an id on it may name
            # a file someone else staged; only the author's own go up.
            if not _owns_attachment(attachment_id, author_email):
                logger.warning(
                    "Skipping an attachment the draft's author did not stage"
                )
                continue
            attachment_dir = _attachment_dir(attachment_id)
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
            _discard_attachment(attachment_id)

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
                    _upload_attachments(
                        note.published_note_id, note.attachment_ids, note.user_email
                    )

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
                    l
                    for l in links
                    if not (isinstance(l, Playlist) and l.id == playlist_id)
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
                _upload_attachments(note_id, note.attachment_ids, note.user_email)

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
    dependencies=[Depends(require_playlist_access)],
    tags=["Publishing", "Transcription"],
    summary="Publish a version's captured transcript",
    description=(
        "Push the stored transcript for a version to the production tracking "
        "system as a single custom-entity row. Idempotent via body_hash. "
        "Requires `DNA_ENABLE_TRANSCRIPT_PUBLISH=true` on the backend (404 "
        "otherwise) and a meeting linked to the playlist via its metadata."
    ),
    response_model=PublishTranscriptResponse,
    responses=error_responses(404, 422, 500, 501, 502),
)
@with_auth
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
        transcript_entity_name,
    )

    metadata = await storage.get_playlist_metadata(playlist_id)
    if metadata is None or not metadata.meeting_id:
        raise HTTPException(
            status_code=422,
            detail="Playlist has no meeting associated yet",
        )
    if not metadata.platform:
        # Empty platform would be rejected downstream as an opaque SG schema
        # fault; surface a clean 422 instead.
        raise HTTPException(
            status_code=422,
            detail="Playlist metadata has no platform recorded",
        )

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
        playlist_id, request.version_id, metadata.meeting_id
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
        raise HTTPException(status_code=404, detail=str(e))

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
                meeting_id=metadata.meeting_id,
                meeting_date=payload.meeting_date,
                platform=metadata.platform,
                body=payload.body,
            )
            outcome = "created"
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))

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
                meeting_id=metadata.meeting_id,
                entity_type=entity_type,
                entity_id=entity_id,
                name=name,
                author_email=current_user.email,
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
        )

    return PublishTranscriptResponse(
        transcript_entity_id=entity_id,
        outcome=outcome,
        segments_count=payload.segments_count,
    )


@app.get(
    "/playlists/{playlist_id}/published-transcripts",
    dependencies=[Depends(require_playlist_access)],
    tags=["Publishing", "Transcription"],
    summary="List a playlist's published transcripts",
    description=(
        "Transcript rows already pushed to the production tracking system for "
        "this playlist, with their names. Empty when none were published."
    ),
    response_model=list[PublishedTranscriptSummary],
)
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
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
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
    tags=["Draft Notes"],
    summary="Get all draft notes for a version",
    description="Retrieve all users' draft notes for the specified playlist/version.",
    response_model=list[DraftNote],
)
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
    tags=["Draft Notes"],
    summary="Get draft note for a user",
    description="Retrieve a specific user's draft note for the playlist/version.",
    response_model=Optional[DraftNote],
)
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
    tags=["Draft Notes"],
    summary="Create or update a draft note",
    description=(
        "Create or update a user's draft note for the playlist/version. Only "
        "the fields present in the body change. Use `version_id` `-1` for the "
        "playlist-level scratch note."
    ),
    response_model=DraftNote,
)
@with_auth
async def upsert_draft_note(
    playlist_id: str,
    version_id: str,
    user_email: str,
    data: DraftNoteUpdate,
    provider: StorageProviderDep,
    _: SelfUserDep,
) -> DraftNote:
    """Create or update the caller's own draft note.

    Owner-only, because publishing creates the note in the owner's name.
    """

    return await provider.upsert_draft_note(user_email, playlist_id, version_id, data)


@app.delete(
    "/playlists/{playlist_id}/versions/{version_id}/draft-notes/{user_email}",
    dependencies=[Depends(require_playlist_access)],
    tags=["Draft Notes"],
    summary="Delete a draft note",
    description="Delete a user's draft note for the playlist/version.",
    response_model=bool,
    responses=error_responses(404),
)
@with_auth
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
    dependencies=[Depends(require_playlist_access)],
    tags=["Playlist Metadata"],
    summary="Get playlist metadata",
    description="Retrieve metadata for a playlist including in-review version and meeting ID.",
    response_model=Optional[PlaylistMetadata],
)
@with_auth
async def get_playlist_metadata(
    playlist_id: str,
    provider: StorageProviderDep,
    _: CurrentUserDep,
) -> Optional[PlaylistMetadata]:
    """Get playlist metadata."""
    return await provider.get_playlist_metadata(playlist_id)


@app.put(
    "/playlists/{playlist_id}/metadata",
    dependencies=[Depends(require_playlist_access)],
    tags=["Playlist Metadata"],
    summary="Create or update playlist metadata",
    description=(
        "Create or update metadata for a playlist (in-review version and meeting ID). "
        "When in_review or in_review_pinned is set, broadcasts "
        "playlist.in_review_changed to connected clients. While the in-review "
        "version is pinned, moving in_review to a different version is rejected "
        "with 409 unless the same request sets in_review_pinned to false. "
        "A non-null in_review must be a version on the playlist; null clears "
        "in_review without a membership check."
    ),
    response_model=PlaylistMetadata,
    responses=error_responses(400, 404, 409),
)
@with_auth
async def upsert_playlist_metadata(
    playlist_id: str,
    data: PlaylistMetadataUpdate,
    provider: StorageProviderDep,
    prodtrack: ProdtrackProviderDep,
    _: CurrentUserDep,
) -> PlaylistMetadata:
    """Create or update playlist metadata.

    When ``in_review`` or ``in_review_pinned`` is set, broadcasts
    ``playlist.in_review_changed`` so connected clients can update the
    in-review indicator and pin state.
    """
    if data.in_review is not None:
        existing = await provider.get_playlist_metadata(playlist_id)
        if (
            existing is not None
            and existing.in_review_pinned
            and data.in_review != existing.in_review
            and data.in_review_pinned is not False
        ):
            raise HTTPException(
                status_code=409,
                detail="The in-review version is pinned; unpin it to change it",
            )
        try:
            versions = prodtrack.get_versions_for_playlist(playlist_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        version_ids = {str(version.id) for version in versions}
        if data.in_review not in version_ids:
            raise HTTPException(
                status_code=400,
                detail=(f"Version {data.in_review} is not on playlist {playlist_id}"),
            )
    metadata = await provider.upsert_playlist_metadata(playlist_id, data)
    if data.in_review is not None or data.in_review_pinned is not None:
        event_publisher = get_event_publisher()
        await event_publisher.publish(
            EventType.PLAYLIST_IN_REVIEW_CHANGED,
            {
                "playlist_id": playlist_id,
                "in_review": metadata.in_review,
                "in_review_pinned": metadata.in_review_pinned,
            },
        )
    return metadata


@app.delete(
    "/playlists/{playlist_id}/metadata",
    dependencies=[Depends(require_playlist_access)],
    tags=["Playlist Metadata"],
    summary="Delete playlist metadata",
    description="Delete metadata for a playlist.",
    response_model=bool,
    responses=error_responses(404),
)
@with_auth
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
@with_auth
async def get_user_settings(
    user_email: str,
    provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> UserSettingsResponse:
    """Get user settings."""
    stored = await provider.get_user_settings(user_email)
    if stored is None:
        return _empty_user_settings_response(user_email)
    return _user_settings_to_response(stored)


@app.put(
    "/users/{user_email}/settings",
    tags=["User Settings"],
    summary="Create or update user settings",
    description="Create or update settings for a user.",
    response_model=UserSettingsResponse,
    responses=error_responses(403),
)
@with_auth
async def upsert_user_settings(
    user_email: str,
    data: UserSettingsUpdate,
    provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> UserSettingsResponse:
    """Create or update user settings."""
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
@with_auth
async def delete_user_settings(
    user_email: str,
    provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> bool:
    """Delete user settings."""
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
@with_auth
async def list_qc_checks(
    user_email: str,
    storage_provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> list[NoteQCCheck]:
    """Return the QC checks a user has defined for their draft notes."""
    return await storage_provider.get_qc_checks(user_email)


@app.post(
    "/users/{user_email}/qc-checks",
    tags=["Note QC"],
    summary="Create a note QC check",
    response_model=NoteQCCheck,
    status_code=201,
    responses=error_responses(403),
)
@with_auth
async def create_qc_check(
    user_email: str,
    data: NoteQCCheckCreate,
    storage_provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> NoteQCCheck:
    """Create a QC check that runs against the user's draft notes at publish time."""
    return await storage_provider.create_qc_check(user_email, data)


@app.put(
    "/users/{user_email}/qc-checks/{check_id}",
    tags=["Note QC"],
    summary="Update a note QC check",
    response_model=NoteQCCheck,
    responses=error_responses(403, 404),
)
@with_auth
async def update_qc_check(
    user_email: str,
    check_id: str,
    data: NoteQCCheckUpdate,
    storage_provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> NoteQCCheck:
    """Update an existing QC check. Returns 404 if the check does not exist."""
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
@with_auth
async def delete_qc_check(
    user_email: str,
    check_id: str,
    storage_provider: StorageProviderDep,
    _current_user: SelfUserDep,
) -> None:
    """Delete a QC check. Returns 404 if the check does not exist."""
    deleted = await storage_provider.delete_qc_check(user_email, check_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="QC check not found")


@app.post(
    "/playlists/{playlist_id}/versions/{version_id}/run-qc-checks",
    dependencies=[Depends(require_playlist_access)],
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
@with_auth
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
    "/transcription/bot",
    tags=["Transcription"],
    summary="Dispatch a bot to a meeting",
    description=(
        "Start a transcription bot that joins the specified meeting. Zoom "
        "requires `meeting_url`; a passcode is only honoured as the link's "
        "`pwd` parameter."
    ),
    response_model=BotSession,
    status_code=201,
    responses=error_responses(400),
)
@with_auth
async def dispatch_bot(
    request: DispatchBotRequest,
    transcription_provider: TranscriptionProviderDep,
    storage_provider: StorageProviderDep,
    transcription_service: TranscriptionServiceDep,
    current_user: CurrentUserDep,
) -> BotSession:
    """Dispatch a transcription bot to a meeting."""
    await _require_playlist_access_async(current_user, request.playlist_id)
    try:
        session = await transcription_provider.dispatch_bot(
            platform=request.platform,
            meeting_id=request.meeting_id,
            playlist_id=request.playlist_id,
            passcode=request.passcode,
            bot_name=request.bot_name,
            language=request.language,
            meeting_url=request.meeting_url,
        )

        await storage_provider.upsert_playlist_metadata(
            request.playlist_id,
            PlaylistMetadataUpdate(
                meeting_id=request.meeting_id,
                platform=request.platform.value,
                vexa_meeting_id=session.vexa_meeting_id,
                transcription_paused=False,
                clear_resumed_at=True,
            ),
        )

        await transcription_service.subscribe_to_meeting(
            platform=request.platform.value,
            meeting_id=request.meeting_id,
            playlist_id=request.playlist_id,
        )

        event_publisher = get_event_publisher()
        await event_publisher.publish(
            EventType.BOT_STATUS_CHANGED,
            {
                "platform": request.platform.value,
                "meeting_id": request.meeting_id,
                "playlist_id": request.playlist_id,
                "status": "joining",
                "vexa_meeting_id": session.vexa_meeting_id,
            },
        )

        return session
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete(
    "/transcription/bot/{platform}/{meeting_id}",
    tags=["Transcription"],
    summary="Stop a transcription bot",
    description="Stop a transcription bot that is currently in a meeting.",
    response_model=bool,
    responses=error_responses(400),
)
@with_auth
async def stop_bot(
    platform: Platform,
    meeting_id: str,
    transcription_provider: TranscriptionProviderDep,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> bool:
    """Stop a transcription bot."""
    playlist_id = await _require_meeting_access(current_user, meeting_id, storage)
    try:
        event_publisher = get_event_publisher()
        await event_publisher.publish(
            EventType.BOT_STATUS_CHANGED,
            {
                "platform": platform.value,
                "meeting_id": meeting_id,
                "playlist_id": playlist_id,
                "status": "stopping",
            },
        )

        return await transcription_provider.stop_bot(platform, meeting_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get(
    "/transcription/bot/{platform}/{meeting_id}/status",
    tags=["Transcription"],
    summary="Get bot status",
    description="Get the current status of a transcription bot.",
    response_model=BotStatus,
    responses=error_responses(400),
)
@with_auth
async def get_bot_status(
    platform: Platform,
    meeting_id: str,
    transcription_provider: TranscriptionProviderDep,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> BotStatus:
    """Get the status of a transcription bot."""
    await _require_meeting_access(current_user, meeting_id, storage)
    try:
        return await transcription_provider.get_bot_status(platform, meeting_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get(
    "/transcription/transcript/{platform}/{meeting_id}",
    tags=["Transcription"],
    summary="Get transcript",
    description="Get the full transcript for a meeting.",
    response_model=Transcript,
    responses=error_responses(400),
)
@with_auth
async def get_transcript(
    platform: Platform,
    meeting_id: str,
    transcription_provider: TranscriptionProviderDep,
    storage: StorageProviderDep,
    current_user: CurrentUserDep,
) -> Transcript:
    """Get the transcript for a meeting."""
    await _require_meeting_access(current_user, meeting_id, storage)
    try:
        return await transcription_provider.get_transcript(platform, meeting_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get(
    "/transcription/segments/{playlist_id}/{version_id}",
    dependencies=[Depends(require_playlist_access)],
    tags=["Transcription"],
    summary="Get segments for a version",
    description="Get all stored transcript segments for a specific playlist version.",
    response_model=list[StoredSegment],
    responses=error_responses(400),
)
@with_auth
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
        raise HTTPException(status_code=400, detail=str(e))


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
@with_auth
async def get_transcription_languages(
    transcription_provider: TranscriptionProviderDep,
    _: CurrentUserDep,
) -> TranscriptionLanguagesResponse:
    """Get the languages offered by the transcription provider."""
    try:
        return await transcription_provider.get_transcription_languages()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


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
    principal: Optional[AuthPrincipal] = None
    if not auth_enabled():
        user_email = authenticate_ws_token(token)
    else:
        principal = await run_in_threadpool(authenticate_ws_principal, token)
        user_email = principal.email if principal else None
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
                playlist_id = message.get("playlist_id")
                if principal is not None and (
                    playlist_id is None
                    or not await _can_see_playlist(principal, str(playlist_id))
                ):
                    await websocket.send_json(
                        {"type": "error", "error": "forbidden", "ts": message.get("ts")}
                    )
                    continue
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
@with_auth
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
@with_auth
async def generate_note(
    request: GenerateNoteRequest,
    storage_provider: StorageProviderDep,
    prodtrack_provider: ProdtrackProviderDep,
    llm_provider: LLMProviderDep,
    current_user: CurrentUserDep,
) -> GenerateNoteResponse:
    """Generate an AI-powered note suggestion."""
    # The response contains the user's private note prompt.
    if auth_enabled() and not emails_match(request.user_email, current_user.email):
        raise HTTPException(status_code=403, detail="Forbidden")
    await _require_playlist_access_async(current_user, request.playlist_id)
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
        raise HTTPException(status_code=400, detail=str(e))
