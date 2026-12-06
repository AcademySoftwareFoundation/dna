"""HTTP auth dependencies, the ``with_auth`` decorator and ``/auth/*`` routes."""

from __future__ import annotations

import functools
import hashlib
import inspect
import logging
import os
import time
from functools import lru_cache
from typing import Annotated, Any, Callable, Optional, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from dna.auth.email import emails_match
from dna.auth.ttl_cache import TTLCache
from dna.auth_providers.auth_provider_base import (
    AuthPrincipal,
    AuthProviderBase,
    AuthSession,
    AuthUpstreamError,
    IdentityMismatchError,
    auth_provider_name,
    get_auth_provider,
)
from dna.models import AuthLoginRequest, AuthPrincipalResponse, AuthSessionResponse
from dna.openapi_schema import error_responses

logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)

router = APIRouter(tags=["Health"])

REFRESH_COOKIE_NAME = "dna_refresh"
REFRESH_COOKIE_PATH = "/auth"
CSRF_HEADER = "X-DNA-CSRF"
# ShotGrid documents its refresh token as valid for 24 hours after creation.
REFRESH_COOKIE_MAX_AGE = 24 * 60 * 60

_UPSTREAM_UNAVAILABLE = "Authentication service is unavailable. Try again shortly."


@lru_cache
def get_auth_provider_cached() -> AuthProviderBase:
    """Get or create the auth provider singleton."""
    return get_auth_provider()


AuthProviderDep = Annotated[AuthProviderBase, Depends(get_auth_provider_cached)]


@lru_cache
def get_token_cache() -> TTLCache[AuthPrincipal]:
    """Cache of validated tokens, keyed by SHA-256 of the token."""
    return TTLCache(
        ttl_seconds=float(os.getenv("AUTH_TOKEN_CACHE_SECONDS", "60")),
        max_entries=int(os.getenv("AUTH_TOKEN_CACHE_MAX_ENTRIES", "10000")),
    )


def auth_enabled() -> bool:
    """Whether requests must be authenticated (``AUTH_PROVIDER`` is not none)."""
    return auth_provider_name() != "none"


def _validate_token_cached(
    auth_provider: AuthProviderBase, token: str
) -> AuthPrincipal:
    """Validate ``token``, reusing a successful result for a short time.

    Only successes are cached, and never past the token's own expiry.
    """
    if auth_provider_name() == "none":
        return auth_provider.validate_token(token)

    key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cache = get_token_cache()
    principal = cache.get(key)
    if principal is not None:
        return principal

    principal = auth_provider.validate_token(token)
    expires_at = auth_provider.token_expires_at(token)
    max_age = expires_at - time.time() if isinstance(expires_at, (int, float)) else None
    cache.put(key, principal, max_age)
    return principal


def _principal_response(principal: AuthPrincipal) -> AuthPrincipalResponse:
    return AuthPrincipalResponse(
        email=principal.email,
        login=principal.login,
        provider=principal.provider,
        name=principal.name,
        user_id=principal.sub,
    )


def _session_response(session: AuthSession) -> AuthSessionResponse:
    return AuthSessionResponse(
        token=session.token,
        expires_in=session.expires_in,
        principal=_principal_response(session.principal),
    )


def _unavailable(exc: AuthUpstreamError) -> HTTPException:
    """503 with a generic message.

    Only class names are logged: upstream messages can contain the request
    URL, and Google's tokeninfo URL carries the access token.
    """
    cause = exc.__cause__
    logger.warning(
        "Auth provider unavailable: %s%s",
        type(exc).__name__,
        f" ({type(cause).__name__})" if cause is not None else "",
    )
    return HTTPException(status_code=503, detail=_UPSTREAM_UNAVAILABLE)


def get_current_user(
    request: Request,
    auth_provider: AuthProviderDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> AuthPrincipal:
    """Validate the auth token and identity header; return the principal.

    A plain ``def`` so that FastAPI runs the blocking validation in its
    threadpool.

    When AUTH_PROVIDER=none and no bearer token is present, returns an
    anonymous principal for local development. When a bearer token is present
    under none, identity is enforced only if X-User-Id is also present.
    """
    auth_provider_type = auth_provider_name()
    x_user_id = request.headers.get("x-user-id")

    if auth_provider_type == "none" and (
        credentials is None or not credentials.credentials
    ):
        return AuthPrincipal(
            email="anonymous@localhost",
            login="anonymous",
            provider="none",
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="Missing authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        principal = _validate_token_cached(auth_provider, credentials.credentials)
    except AuthUpstreamError as e:
        raise _unavailable(e) from e
    except ValueError as e:
        raise HTTPException(
            status_code=401,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        ) from e

    if not principal.email:
        raise HTTPException(
            status_code=401,
            detail="Missing email claim in authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    enforce_identity = auth_provider_type != "none" or bool(x_user_id)
    if enforce_identity:
        try:
            auth_provider.assert_identity(principal, x_user_id)
        except IdentityMismatchError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e

    return principal


CurrentUserDep = Annotated[AuthPrincipal, Depends(get_current_user)]


def require_self_user(
    user_email: str,
    current_user: CurrentUserDep,
) -> AuthPrincipal:
    """Require that the path ``user_email`` matches the authenticated caller."""
    if not emails_match(user_email, current_user.email):
        raise HTTPException(status_code=403, detail="Forbidden")
    return current_user


SelfUserDep = Annotated[AuthPrincipal, Depends(require_self_user)]


_Endpoint = TypeVar("_Endpoint", bound=Callable[..., Any])
_WITH_AUTH_PARAM = "_dna_with_auth_principal"


def with_auth(endpoint: _Endpoint) -> _Endpoint:
    """Require a valid token and matching identity for an endpoint.

    Goes directly above the endpoint, below the route decorator. It adds
    :func:`get_current_user` to the endpoint's signature, so FastAPI runs it
    on every call and documents the bearer requirement in OpenAPI.
    """
    # Resolve string annotations here, against the endpoint's own module.
    signature = inspect.signature(endpoint, eval_str=True)
    auth_param = inspect.Parameter(
        _WITH_AUTH_PARAM,
        inspect.Parameter.KEYWORD_ONLY,
        annotation=CurrentUserDep,
    )

    if inspect.iscoroutinefunction(endpoint):

        @functools.wraps(endpoint)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            kwargs.pop(_WITH_AUTH_PARAM, None)
            return await endpoint(*args, **kwargs)

        wrapper: Any = async_wrapper
    else:

        @functools.wraps(endpoint)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            kwargs.pop(_WITH_AUTH_PARAM, None)
            return endpoint(*args, **kwargs)

        wrapper = sync_wrapper

    wrapper.__signature__ = signature.replace(
        parameters=[*signature.parameters.values(), auth_param]
    )
    wrapper.__dna_with_auth__ = True
    return wrapper


def is_auth_protected(endpoint: Callable[..., Any]) -> bool:
    """Whether ``endpoint`` was wrapped with :func:`with_auth`."""
    return bool(getattr(endpoint, "__dna_with_auth__", False))


def authenticate_ws_principal(token: Optional[str]) -> Optional[AuthPrincipal]:
    """Validate a WebSocket token; return its principal, or None. Blocking."""
    if not token:
        return None
    try:
        return _validate_token_cached(get_auth_provider_cached(), token)
    except (AuthUpstreamError, ValueError):
        return None


def authenticate_ws_token(token: Optional[str]) -> Optional[str]:
    """Validate a token for a WebSocket connection and return the user email.

    Mirrors ``get_current_user`` but for WebSockets, which cannot use the
    HTTPBearer/Depends flow or identity headers. Returns ``None`` when
    authentication fails.
    """
    if auth_provider_name() == "none":
        if token:
            return get_auth_provider_cached().get_user_email(token)
        return "anonymous@localhost"

    principal = authenticate_ws_principal(token)
    if principal is None:
        return None

    if isinstance(principal, AuthPrincipal):
        return principal.email or None
    if isinstance(principal, dict):
        return principal.get("email")
    email = getattr(principal, "get", lambda *_: None)("email")
    return email if isinstance(email, str) else None


# -----------------------------------------------------------------------------
# Refresh cookie
# -----------------------------------------------------------------------------


def refresh_cookie_settings() -> dict[str, Any]:
    """Attributes of the refresh cookie, from the environment.

    ``strict`` keeps the cookie off every cross-site request. ``none`` is for
    a frontend and API on different sites, such as two ``run.app`` hosts; the
    CSRF header and the explicit CORS list then keep other sites out. ``lax``
    offers nothing either needs, so it is refused.
    """
    samesite = os.getenv("REFRESH_COOKIE_SAMESITE", "strict").lower()
    if samesite not in ("strict", "none"):
        raise ValueError("REFRESH_COOKIE_SAMESITE must be strict or none")
    secure = os.getenv("REFRESH_COOKIE_SECURE", "true").lower() != "false"
    if samesite == "none" and not secure:
        raise ValueError("REFRESH_COOKIE_SAMESITE=none requires a Secure cookie")
    return {
        "httponly": True,
        "secure": secure,
        "samesite": samesite,
        "path": REFRESH_COOKIE_PATH,
    }


def _set_refresh_cookie(response: Response, session: AuthSession) -> None:
    if session.refresh_token:
        response.set_cookie(
            REFRESH_COOKIE_NAME,
            session.refresh_token,
            max_age=REFRESH_COOKIE_MAX_AGE,
            **refresh_cookie_settings(),
        )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE_NAME, **refresh_cookie_settings())


def _require_csrf_header(request: Request) -> None:
    """Require the CSRF header, which a cross-site form cannot send."""
    if request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status_code=403, detail=f"Missing {CSRF_HEADER} header")


# -----------------------------------------------------------------------------
# Routes (plain ``def``: provider calls block, so they run in the threadpool)
# -----------------------------------------------------------------------------


@router.post(
    "/auth/login",
    summary="Authenticate with the configured auth provider",
    description=(
        "Exchange username and password for an access token. Used by password "
        "providers such as ShotGrid. The provider's refresh token, if any, is "
        "set as an HttpOnly cookie. Nothing is stored server-side."
    ),
    response_model=AuthSessionResponse,
    responses=error_responses(401, 501, 503),
)
def auth_login(
    body: AuthLoginRequest,
    response: Response,
    auth_provider: AuthProviderDep,
) -> AuthSessionResponse:
    """Login via the configured auth provider."""
    try:
        session = auth_provider.authenticate(
            body.username, body.password, body.auth_token
        )
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e
    except AuthUpstreamError as e:
        raise _unavailable(e) from e
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e
    _set_refresh_cookie(response, session)
    return _session_response(session)


@router.post(
    "/auth/refresh",
    summary="Refresh an access token",
    description=(
        "Exchange the refresh cookie for a new access token and a new refresh "
        f"cookie. Requires the `{CSRF_HEADER}: 1` header."
    ),
    response_model=AuthSessionResponse,
    responses=error_responses(401, 403, 501, 503),
)
def auth_refresh(
    request: Request,
    response: Response,
    auth_provider: AuthProviderDep,
) -> AuthSessionResponse:
    """Refresh via the configured auth provider using the refresh cookie."""
    _require_csrf_header(request)
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_token:
        raise HTTPException(status_code=401, detail="No refresh session")
    try:
        session = auth_provider.refresh(refresh_token)
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from e
    except AuthUpstreamError as e:
        raise _unavailable(e) from e
    except ValueError as e:
        # Leave the cookie alone: refresh tokens are single-use, so this may be
        # a tab that lost a race, and clearing it could erase the winner's.
        raise HTTPException(status_code=401, detail=str(e)) from e
    _set_refresh_cookie(response, session)
    return _session_response(session)


@router.post(
    "/auth/logout",
    summary="Sign out",
    description=(
        f"Clear the refresh cookie. Requires the `{CSRF_HEADER}: 1` header. "
        "The provider offers no way to revoke its tokens, so an access token "
        "already issued stays valid until it expires."
    ),
    status_code=204,
    response_model=None,
    responses=error_responses(403),
)
def auth_logout(request: Request, response: Response) -> None:
    """Clear the refresh cookie."""
    _require_csrf_header(request)
    _clear_refresh_cookie(response)


@router.get(
    "/auth/me",
    summary="Return the authenticated principal",
    response_model=AuthPrincipalResponse,
    responses=error_responses(401, 403, 503),
)
@with_auth
def auth_me(current_user: CurrentUserDep) -> AuthPrincipalResponse:
    """Return the principal derived from the bearer token and identity header."""
    return _principal_response(current_user)
