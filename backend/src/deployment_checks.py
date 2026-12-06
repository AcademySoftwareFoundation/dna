"""Settings that must not be left open when sign-in is on."""

from __future__ import annotations

import logging
import os

from auth_helpers import auth_enabled, refresh_cookie_settings

from dna.cors_settings import allows_any_origin

logger = logging.getLogger(__name__)


def check_auth_settings(*, extension_transcription: bool) -> None:
    """Refuse to start with a setting that undermines sign-in.

    Only checked when sign-in is on, so open local development keeps working.

    Raises:
        RuntimeError: Naming every setting that has to change.
    """
    if not auth_enabled():
        return

    problems: list[str] = []
    if extension_transcription and not os.getenv("DNA_EXTENSION_KEY", "").strip():
        problems.append(
            "DNA_EXTENSION_KEY must be set while extension transcription is "
            "enabled: without it any signed-in user can ingest transcripts"
        )
    if allows_any_origin():
        problems.append(
            "CORS_ALLOWED_ORIGINS must list the frontend origins: a wildcard "
            "lets any website call the API and turns credentials off"
        )
    try:
        cookie = refresh_cookie_settings()
    except ValueError as exc:
        problems.append(str(exc))
    else:
        if cookie["samesite"] == "none":
            logger.warning(
                "The refresh cookie is SameSite=None, so it travels with "
                "cross-site requests; only the CSRF header and the CORS list "
                "keep other sites from using it. Prefer serving the frontend "
                "and API from one site."
            )

    if problems:
        bullets = "\n".join(f"- {problem}" for problem in problems)
        raise RuntimeError(f"Unsafe settings for signed-in use:\n{bullets}")
