"""Readiness: the startup check of the ShotGrid script account and /health."""

from __future__ import annotations

from unittest import mock


def test_health_reports_failed_shotgrid_check(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "_startup_checks", {"shotgrid": False})
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "shotgrid": False}


def test_health_ok_when_checks_pass(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "_startup_checks", {"shotgrid": True})
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "shotgrid": True}


def test_startup_check_reports_bad_credentials(monkeypatch):
    import main

    monkeypatch.setattr(
        "dna.prodtrack_providers.shotgrid.ShotgridProvider",
        mock.Mock(side_effect=ValueError("bad key")),
    )
    assert main._verify_shotgrid_script_credentials() is False
