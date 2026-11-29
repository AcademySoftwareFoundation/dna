"""Auth flow: with_auth on every route, token validation and caching, per-user sudo,
ShotGrid error mapping, the refresh cookie, and the ShotGrid identity rules.
"""

from __future__ import annotations

import base64
import json
import time
from unittest import mock

import pytest
from auth_helpers import is_auth_protected
from fastapi.routing import APIRoute
from shotgun_api3 import AuthenticationFault, Fault

from dna.auth.ttl_cache import TTLCache
from dna.auth_providers.auth_provider_base import AuthPrincipal, AuthSession
from dna.auth_providers.shotgrid_auth_provider import ShotgridAuthProvider
from dna.prodtrack_providers.prodtrack_provider_base import UserScopedProviderPool
from tests.auth_support import ARTIST, HEADERS

PUBLIC_ROUTES = {
    ("GET", "/"),
    ("GET", "/health"),
    ("POST", "/test/broadcast-transcript"),
    ("GET", "/api/mock-thumbnails/{version_id}"),
    ("GET", "/version-statuses"),
    ("GET", "/transcription/extension/health"),
    ("POST", "/auth/login"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
}


def test_every_non_public_route_is_wrapped_with_auth(app):
    unprotected = sorted(
        f"{method} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
        if (method, route.path) not in PUBLIC_ROUTES
        and not is_auth_protected(route.endpoint)
    )
    assert not unprotected, f"Routes missing @with_auth: {unprotected}"


def test_public_route_list_has_no_stale_entries(app):
    existing = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert PUBLIC_ROUTES <= existing


def test_with_auth_rejects_missing_token(client, shotgrid_auth):
    response = client.get("/models")
    assert response.status_code == 401


def test_with_auth_rejects_mismatched_identity(client, shotgrid_auth):
    response = client.get(
        "/models",
        headers={"Authorization": "Bearer sg-token", "X-User-Id": "x@studio.com"},
    )
    assert response.status_code == 403


def test_with_auth_hides_upstream_details_on_503(client, shotgrid_auth):
    from dna.auth_providers.auth_provider_base import AuthUpstreamError

    shotgrid_auth.validate.side_effect = AuthUpstreamError(
        "https://internal.example/api unreachable"
    )
    response = client.get("/auth/me", headers=HEADERS)
    assert response.status_code == 503
    assert "internal.example" not in response.text


def test_upstream_error_details_are_not_logged(client, shotgrid_auth, caplog):
    """Upstream messages can embed a URL carrying the token (Google tokeninfo)."""
    from dna.auth_providers.auth_provider_base import AuthUpstreamError

    shotgrid_auth.validate.side_effect = AuthUpstreamError(
        "Max retries exceeded with url: /tokeninfo?access_token=ya29.secret"
    )
    with caplog.at_level("WARNING"):
        assert client.get("/auth/me", headers=HEADERS).status_code == 503
    assert "ya29.secret" not in caplog.text
    assert "AuthUpstreamError" in caplog.text


def test_token_validation_is_cached(client, shotgrid_auth):
    for _ in range(3):
        assert client.get("/auth/me", headers=HEADERS).status_code == 200
    assert shotgrid_auth.validate.call_count == 1


def test_failed_validation_is_not_cached(client, shotgrid_auth):
    shotgrid_auth.validate.side_effect = [ValueError("expired"), ARTIST]
    assert client.get("/auth/me", headers=HEADERS).status_code == 401
    assert client.get("/auth/me", headers=HEADERS).status_code == 200


def test_cache_never_outlives_token_expiry(client, shotgrid_auth):
    shotgrid_auth.token_expires_at.return_value = time.time() - 1
    client.get("/auth/me", headers=HEADERS)
    client.get("/auth/me", headers=HEADERS)
    assert shotgrid_auth.validate.call_count == 2


def test_ttl_cache_expiry_and_size_bound():
    cache: TTLCache[int] = TTLCache(ttl_seconds=60, max_entries=2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("c", 3)
    assert cache.get("a") is None  # evicted, least recently used
    assert cache.get("c") == 3
    cache.put("d", 4, max_age_seconds=0)
    assert cache.get("d") is None  # max age can only shorten the TTL


def test_requests_run_as_signed_in_user(
    client, shotgrid_auth, user_pool, script_provider
):
    from dna.models.entity import Version

    user_pool.provider.get_entity.return_value = Version(id="7", name="v7")
    response = client.get("/version/7", headers=HEADERS)
    assert response.status_code == 200
    assert user_pool.logins == ["artist"]
    script_provider.get_entity.assert_not_called()


def test_missing_login_fails_closed(client, shotgrid_auth, user_pool, script_provider):
    shotgrid_auth.validate.return_value = AuthPrincipal(
        email="artist@studio.com", login="", provider="shotgrid"
    )
    response = client.get("/version/7", headers=HEADERS)
    assert response.status_code == 401
    script_provider.get_entity.assert_not_called()
    assert user_pool.logins == []


def test_other_auth_providers_keep_script_account(
    client, monkeypatch, user_pool, script_provider
):
    from dna.models.entity import Version

    monkeypatch.setenv("AUTH_PROVIDER", "none")
    script_provider.get_entity.return_value = Version(id="7", name="v7")
    assert client.get("/version/7").status_code == 200
    assert user_pool.logins == []


def test_version_statuses_stay_public(
    client, shotgrid_auth, user_pool, script_provider
):
    script_provider.get_version_statuses.return_value = []
    assert client.get("/version-statuses").status_code == 200
    assert user_pool.logins == []


def test_factory_requires_non_empty_sudo_login(monkeypatch):
    from dna.prodtrack_providers.prodtrack_provider_base import get_prodtrack_provider

    monkeypatch.setenv("PRODTRACK_PROVIDER", "shotgrid")
    monkeypatch.setenv("SHOTGRID_URL", "https://example.shotgunstudio.com")
    monkeypatch.setenv("SHOTGRID_SCRIPT_NAME", "dna")
    monkeypatch.setenv("SHOTGRID_API_KEY", "key")
    with pytest.raises(ValueError, match="non-empty login"):
        get_prodtrack_provider(sudo_login=" ")


def test_pool_reuses_per_login_and_discards_failed():
    created = []

    def factory(login):
        created.append(login)
        return mock.Mock(name=f"provider-{len(created)}")

    pool = UserScopedProviderPool(factory)
    with pool.acquire("artist") as first:
        pass
    with pool.acquire("artist") as second:
        pass
    assert first is second
    with pool.acquire("lead") as lead:
        assert lead is not first

    with pytest.raises(RuntimeError):
        with pool.acquire("artist") as failed:
            raise RuntimeError("request failed")
    with pool.acquire("artist") as after_failure:
        assert after_failure is not failed


def test_pool_never_shares_a_provider_concurrently():
    pool = UserScopedProviderPool(lambda login: mock.Mock())
    with pool.acquire("artist") as a, pool.acquire("artist") as b:
        assert a is not b


def test_pool_requires_login():
    pool = UserScopedProviderPool(lambda login: mock.Mock())
    with pytest.raises(ValueError):
        with pool.acquire(""):
            pass


def test_dna_data_refused_when_project_hidden(
    client, shotgrid_auth, user_pool, storage
):
    user_pool.provider.get_entity.side_effect = ValueError("Entity not found")
    response = client.get("/projects/85/glossary", headers=HEADERS)
    assert response.status_code == 403
    storage.get_project_glossary.assert_not_called()


def test_dna_data_served_and_access_cached(client, shotgrid_auth, user_pool, storage):
    for _ in range(2):
        assert client.get("/projects/85/glossary", headers=HEADERS).status_code == 200
    user_pool.provider.get_entity.assert_called_once_with(
        "project", "85", resolve_links=False
    )


def test_access_check_off_without_shotgrid_auth(
    client, monkeypatch, user_pool, storage
):
    monkeypatch.setenv("AUTH_PROVIDER", "none")
    assert client.get("/projects/85/glossary").status_code == 200
    assert user_pool.logins == []


@pytest.mark.parametrize(
    "fault,status",
    [
        (AuthenticationFault("user is deactivated"), 401),
        (Fault("Permission denied for Version"), 403),
        (Fault("internal db error at 10.0.0.5"), 503),
    ],
)
def test_shotgrid_faults_map_to_status(
    client, shotgrid_auth, user_pool, script_provider, fault, status
):
    user_pool.provider.get_entity.side_effect = fault
    response = client.get("/version/7", headers=HEADERS)
    assert response.status_code == status
    assert "10.0.0.5" not in response.text


def _session(token="access-1", refresh="refresh-1"):
    return AuthSession(
        token=token, refresh_token=refresh, expires_in=600, principal=ARTIST
    )


def test_login_sets_httponly_cookie_and_hides_refresh_token(client, auth_provider):
    auth_provider.authenticate.return_value = _session()
    response = client.post(
        "/auth/login", json={"username": "artist", "password": "secret"}
    )
    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    cookie = response.headers["set-cookie"]
    assert "dna_refresh=refresh-1" in cookie
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/auth"):
        assert attribute in cookie


def test_refresh_requires_csrf_header(client, auth_provider):
    response = client.post("/auth/refresh", cookies={"dna_refresh": "refresh-1"})
    assert response.status_code == 403
    auth_provider.refresh.assert_not_called()


def test_refresh_without_cookie_is_401(client, auth_provider):
    response = client.post("/auth/refresh", headers={"X-DNA-CSRF": "1"})
    assert response.status_code == 401


def test_rejected_refresh_leaves_cookie_alone(client, auth_provider):
    """A refresh that lost a race with another tab must not erase its cookie."""
    auth_provider.refresh.side_effect = ValueError("Token Expired")
    response = client.post(
        "/auth/refresh",
        headers={"X-DNA-CSRF": "1"},
        cookies={"dna_refresh": "refresh-1"},
    )
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_logout_requires_csrf_and_clears_cookie(client):
    assert client.post("/auth/logout").status_code == 403
    response = client.post("/auth/logout", headers={"X-DNA-CSRF": "1"})
    assert response.status_code == 204
    assert 'dna_refresh=""' in response.headers["set-cookie"]


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _jwt(claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    return f"aaa.{payload.rstrip('=')}.ccc"


def _user(user_id=42, login="artist", status="act"):
    attributes = {"login": login, "email": "artist@studio.com", "name": "Artist"}
    if status is not None:
        attributes["sg_status_list"] = status
    return _Response(200, {"data": {"id": user_id, "attributes": attributes}})


def _sg_provider(http):
    return ShotgridAuthProvider(
        site_url="https://example.shotgunstudio.com", http_client=http
    )


def test_inactive_shotgrid_account_is_refused():
    http = mock.Mock()
    http.get.return_value = _user(status="dis")
    with pytest.raises(ValueError, match="not active"):
        _sg_provider(http).validate_token("opaque-token")


def test_login_is_never_derived_from_email():
    http = mock.Mock()
    http.get.return_value = _user(login=None)
    with pytest.raises(ValueError, match="missing email or login"):
        _sg_provider(http).validate_token("opaque-token")


def test_generic_sub_claim_is_not_trusted_as_user_id():
    http = mock.Mock()
    http.get.return_value = _user()
    _sg_provider(http).validate_token(_jwt({"sub": "999"}))
    assert "/entity/human_users/me" in http.get.call_args.args[0]


def test_user_claim_trusted_only_for_human_user():
    http = mock.Mock()
    http.get.return_value = _user()
    _sg_provider(http).validate_token(_jwt({"user": {"type": "ApiUser", "id": 5}}))
    assert "/entity/human_users/me" in http.get.call_args.args[0]


def test_login_identity_comes_from_token_not_username():
    http = mock.Mock()
    http.post.return_value = _Response(
        200, {"access_token": "opaque", "refresh_token": "r", "expires_in": 600}
    )
    http.get.return_value = _Response(200, {"data": []})
    with pytest.raises(ValueError):
        _sg_provider(http).authenticate("artist", "secret")
    # Only the token's own user was looked up; never a search by username.
    assert all("filter[login]" not in c.args[0] for c in http.get.call_args_list)


def test_token_expiry_read_from_exp_claim():
    provider = _sg_provider(mock.Mock())
    assert provider.token_expires_at(_jwt({"exp": 1700000000})) == 1700000000.0
    assert provider.token_expires_at("opaque") is None
