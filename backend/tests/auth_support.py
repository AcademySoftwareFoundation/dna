"""Shared stand-ins for the auth tests."""

from __future__ import annotations

from contextlib import contextmanager
from unittest import mock

from dna.auth_providers.auth_provider_base import AuthPrincipal, AuthProviderBase

ARTIST = AuthPrincipal(
    email="artist@studio.com", login="artist", provider="shotgrid", sub="187"
)
HEADERS = {"Authorization": "Bearer sg-token", "X-User-Id": "artist@studio.com"}


class StubAuthProvider(AuthProviderBase):
    """Real identity check from the base class; upstream calls are mocks."""

    provider_name = "shotgrid"

    def __init__(self):
        self.validate = mock.Mock(return_value=ARTIST)
        self.token_expires_at = mock.Mock(return_value=None)
        self.authenticate = mock.Mock()
        self.refresh = mock.Mock()

    def validate_token(self, token):
        return self.validate(token)


class RecordingPool:
    """Stands in for the provider pool and records which login was used."""

    def __init__(self, provider):
        self.provider = provider
        self.logins: list[str] = []

    @contextmanager
    def acquire(self, login):
        self.logins.append(login)
        yield self.provider
