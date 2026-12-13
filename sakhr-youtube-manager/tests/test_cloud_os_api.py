"""Tests for Phase 2 Cloud OS backend upgrades in sakhr-youtube-manager."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from core.config import ManagerSettings


def test_manager_cors_auth_and_capabilities(tmp_path: Path) -> None:
    cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_secured",
        llm_provider="mock",
        require_auth=True,
        jwt_secret="super-secret-sakhr-jwt-key-1234",
    )
    app = create_app(settings=cfg)
    client = TestClient(app)

    caps_resp = client.get("/api/v1/system/capabilities")
    assert caps_resp.status_code == 200
    caps = caps_resp.json()
    by_id = {c["id"]: c["status"] for c in caps["capabilities"]}
    assert by_id["llm_strategy"] == "CREDENTIALS_REQUIRED"
    assert by_id["youtube_oauth"] == "CREDENTIALS_REQUIRED"
    assert by_id["youtube_live_publish"] == "CREDENTIALS_REQUIRED"
    assert by_id["studio_bridge"] == "LIVE"

    # Protected route rejects missing bearer token
    assert client.get("/api/v1/console/overview").status_code == 401

    boot = client.post("/api/v1/auth/bootstrap", json={"operator_id": "yt_director", "role": "operator"})
    assert boot.status_code == 200
    token = boot.json()["access_token"]

    overview = client.get(
        "/api/v1/console/overview",
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "http://localhost:3000",
        },
    )
    assert overview.status_code == 200
    assert overview.headers.get("access-control-allow-origin") == "http://localhost:3000"
