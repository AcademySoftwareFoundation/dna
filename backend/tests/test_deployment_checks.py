"""Startup refuses settings that undermine sign-in."""

from __future__ import annotations

import asyncio
import logging

import pytest
from deployment_checks import check_auth_settings

EXTENSION_ENV = "DNA_ENABLE_EXTENSION_TRANSCRIPTION"


@pytest.fixture(autouse=True)
def safe_deployment(monkeypatch):
    """Sign-in on with every setting safe; each test spoils one."""
    monkeypatch.setenv("AUTH_PROVIDER", "shotgrid")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://dna.studio.com")
    monkeypatch.delenv("REFRESH_COOKIE_SAMESITE", raising=False)
    monkeypatch.delenv("REFRESH_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("DNA_EXTENSION_KEY", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("K_REVISION", raising=False)


def test_safe_settings_start():
    check_auth_settings(extension_transcription=False)


def test_nothing_is_checked_while_sign_in_is_off(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "none")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "*")
    monkeypatch.setenv("REFRESH_COOKIE_SAMESITE", "lax")

    check_auth_settings(extension_transcription=True)


@pytest.mark.parametrize("key", [None, "", "   "])
def test_extension_transcription_needs_a_key(monkeypatch, key):
    if key is not None:
        monkeypatch.setenv("DNA_EXTENSION_KEY", key)

    with pytest.raises(RuntimeError, match="DNA_EXTENSION_KEY"):
        check_auth_settings(extension_transcription=True)


def test_extension_transcription_with_a_key_starts(monkeypatch):
    monkeypatch.setenv("DNA_EXTENSION_KEY", "s3cret")
    check_auth_settings(extension_transcription=True)


def test_a_missing_key_does_not_matter_while_the_extension_is_off():
    check_auth_settings(extension_transcription=False)


def test_wildcard_cors_is_refused(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "*")

    with pytest.raises(RuntimeError, match="CORS_ALLOWED_ORIGINS"):
        check_auth_settings(extension_transcription=False)


def test_no_cors_list_on_cloud_run_is_refused(monkeypatch):
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS")
    monkeypatch.setenv("K_SERVICE", "dna-backend")

    with pytest.raises(RuntimeError, match="CORS_ALLOWED_ORIGINS"):
        check_auth_settings(extension_transcription=False)


def test_no_cors_list_off_cloud_run_uses_the_local_defaults(monkeypatch):
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS")
    check_auth_settings(extension_transcription=False)


def test_lax_cookie_is_refused(monkeypatch):
    monkeypatch.setenv("REFRESH_COOKIE_SAMESITE", "lax")

    with pytest.raises(RuntimeError, match="strict or none"):
        check_auth_settings(extension_transcription=False)


def test_cross_site_cookie_must_be_secure(monkeypatch):
    monkeypatch.setenv("REFRESH_COOKIE_SAMESITE", "none")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "false")

    with pytest.raises(RuntimeError, match="Secure"):
        check_auth_settings(extension_transcription=False)


def test_cross_site_cookie_starts_with_a_warning(monkeypatch, caplog):
    monkeypatch.setenv("REFRESH_COOKIE_SAMESITE", "none")

    with caplog.at_level(logging.WARNING):
        check_auth_settings(extension_transcription=False)

    assert "SameSite=None" in caplog.text


def test_every_problem_is_reported_together(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "*")
    monkeypatch.setenv("REFRESH_COOKIE_SAMESITE", "lax")

    with pytest.raises(RuntimeError) as error:
        check_auth_settings(extension_transcription=True)

    message = str(error.value)
    assert "DNA_EXTENSION_KEY" in message
    assert "CORS_ALLOWED_ORIGINS" in message
    assert "strict or none" in message


def test_the_app_refuses_to_start_with_unsafe_settings(monkeypatch):
    import main

    monkeypatch.setenv(EXTENSION_ENV, "true")

    with pytest.raises(RuntimeError, match="DNA_EXTENSION_KEY"):
        asyncio.run(main.startup_event())
