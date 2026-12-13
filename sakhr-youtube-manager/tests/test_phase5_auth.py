"""Phase 5 & 8 tests: YouTube Manager production auth lockdown and PBKDF2 login."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.auth import hash_password
from core.config import ManagerSettings


def test_manager_production_auth_lockdown_and_login(tmp_path: Path) -> None:
    bad_cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_bad",
        env="production",
        jwt_secret="weak-default-secret",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app(settings=bad_cfg)

    pw_hash = hash_password("yt-ops-secret-42", iterations=50_000)
    prod_cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_prod",
        env="production",
        jwt_secret="Ym9#pK2!vQ8@zL4$rT7^wN1&bF6*dH3%jM5",
        auth_bootstrap_secret="ym-boot-secret-7766",
        operator_username="yt_admin",
        operator_password_hash=pw_hash,
    )
    app = create_app(settings=prod_cfg)
    client = TestClient(app)

    assert client.get("/api/v1/console/overview").status_code == 401
    assert (
        client.post(
            "/api/v1/auth/bootstrap",
            json={"operator_id": "intruder", "bootstrap_secret": "ym-boot-secret-7766"},
        ).status_code
        == 403
    )
    boot_ok = client.post(
        "/api/v1/auth/bootstrap",
        headers={"X-Bootstrap-Secret": "ym-boot-secret-7766"},
        json={"operator_id": "yt_boot", "role": "admin"},
    )
    assert boot_ok.status_code == 200

    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "yt_admin", "password": "bad"},
        ).status_code
        == 401
    )
    login_ok = client.post(
        "/api/v1/auth/login",
        json={"username": "yt_admin", "password": "yt-ops-secret-42"},
    )
    assert login_ok.status_code == 200
    token = login_ok.json()["access_token"]
    assert (
        client.get(
            "/api/v1/console/overview",
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 200
    )
