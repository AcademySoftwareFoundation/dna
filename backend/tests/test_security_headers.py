"""Security headers: HSTS, including behind a TLS-terminating proxy."""

from __future__ import annotations


def test_hsts_sent_behind_tls_proxy(client):
    response = client.get("/health", headers={"X-Forwarded-Proto": "https"})
    assert "max-age=" in response.headers["strict-transport-security"]


def test_no_hsts_over_plain_http(client):
    response = client.get("/health")
    assert "strict-transport-security" not in response.headers
