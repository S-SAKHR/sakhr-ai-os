#!/usr/bin/env python3
"""End-to-end local production smoke test booting Studio (8001), YouTube Manager (8002), and Next.js (3000)."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from cryptography.fernet import Fernet


def _hash_pbkdf2(password: str, iterations: int = 100_000) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    b64_salt = base64.urlsafe_b64encode(salt).rstrip(b"=").decode("ascii")
    b64_dk = base64.urlsafe_b64encode(dk).rstrip(b"=").decode("ascii")
    return f"pbkdf2_sha256${iterations}${b64_salt}${b64_dk}"


def _wait_ready(url: str, name: str, proc: subprocess.Popen[bytes], timeout: float = 45.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=5)
            raise RuntimeError(
                f"{name} exited early ({proc.returncode}).\nSTDOUT:\n{out.decode(errors='ignore')}\nSTDERR:\n{err.decode(errors='ignore')}"
            )
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code < 500:
                return
        except Exception:
            pass
        time.sleep(0.35)
    raise RuntimeError(f"Timed out waiting for {name} at {url}")


def _terminate_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=5)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            proc.kill()


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    studio_dir = root / "sakhr-sci-fi-studio"
    yt_dir = root / "sakhr-youtube-manager"
    web_dir = root / "apps" / "web"

    studio_url = "http://127.0.0.1:8001"
    yt_url = "http://127.0.0.1:8002"
    web_url = "http://127.0.0.1:3000"

    jwt_secret = secrets.token_hex(32)
    bootstrap_secret = secrets.token_urlsafe(32)
    vault_key = Fernet.generate_key().decode("ascii")
    operator_user = "smoke_director"
    operator_pass = "SmokeTest#Prod!2026"
    pw_hash = _hash_pbkdf2(operator_pass)

    procs: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryDirectory(prefix="sakhr_prod_smoke_") as tmp:
        tmp_path = Path(tmp)
        shared_env = os.environ.copy()
        shared_env.update(
            {
                "ENVIRONMENT": "production",
                "SAKHR_REQUIRE_AUTH": "true",
                "JWT_SECRET": jwt_secret,
                "AUTH_BOOTSTRAP_SECRET": bootstrap_secret,
                "OPERATOR_USERNAME": operator_user,
                "OPERATOR_PASSWORD_HASH": pw_hash,
                "CORS_ALLOWED_ORIGINS": "http://127.0.0.1:3000,http://localhost:3000",
                "STORAGE_BACKEND": "sqlite",
            }
        )

        studio_env = shared_env.copy()
        studio_env.update(
            {
                "STUDIO_ENV": "production",
                "STUDIO_LLM_PROVIDER": "mock",
                "STUDIO_STORAGE_DIR": str(tmp_path / "studio_storage"),
            }
        )

        yt_env = shared_env.copy()
        yt_env.update(
            {
                "YM_ENV": "production",
                "YM_LLM_PROVIDER": "mock",
                "YM_STORAGE_DIR": str(tmp_path / "yt_storage"),
                "YM_STUDIO_BASE_URL": studio_url,
                "YM_TOKEN_VAULT_KEY": vault_key,
                "YOUTUBE_LIVE_MODE": "false",
                "YM_YOUTUBE_LIVE_PUBLISH_ENABLED": "false",
            }
        )

        web_env = os.environ.copy()
        web_env.update(
            {
                "NODE_ENV": "production",
                "NEXT_PUBLIC_STUDIO_API_URL": studio_url,
                "NEXT_PUBLIC_YOUTUBE_API_URL": yt_url,
                "PORT": "3000",
                "HOSTNAME": "127.0.0.1",
            }
        )

        try:
            print("[1/6] Booting sakhr-sci-fi-studio (8001), sakhr-youtube-manager (8002), apps/web (3000) under ENVIRONMENT=production...")
            p_studio = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "api.app:app", "--host", "127.0.0.1", "--port", "8001"],
                cwd=str(studio_dir),
                env=studio_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            procs.append(p_studio)

            p_yt = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "api.app:app", "--host", "127.0.0.1", "--port", "8002"],
                cwd=str(yt_dir),
                env=yt_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            procs.append(p_yt)

            p_web = subprocess.Popen(
                ["npm", "run", "start", "--", "-H", "127.0.0.1", "-p", "3000"],
                cwd=str(web_dir),
                env=web_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            procs.append(p_web)

            _wait_ready(f"{studio_url}/health", "sakhr-sci-fi-studio", p_studio)
            _wait_ready(f"{yt_url}/health", "sakhr-youtube-manager", p_yt)
            _wait_ready(f"{web_url}/command-center", "apps/web", p_web)

            with httpx.Client(timeout=90.0) as client:
                # a) Bootstrap guard (403 without X-Bootstrap-Secret)
                print("[2/6] Verifying production auth lockdown (403 bootstrap guard & PBKDF2 login)...")
                assert client.get(f"{studio_url}/api/v1/health").status_code == 200
                assert client.get(f"{yt_url}/api/v1/health").status_code == 200
                assert client.get(f"{studio_url}/api/v1/models").status_code == 401
                assert client.get(f"{yt_url}/api/v1/console/overview").status_code == 401

                assert (
                    client.post(
                        f"{studio_url}/api/v1/auth/bootstrap",
                        json={"operator_id": "intruder", "bootstrap_secret": bootstrap_secret},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        f"{yt_url}/api/v1/auth/bootstrap",
                        json={"operator_id": "intruder"},
                    ).status_code
                    == 403
                )

                # b) Login on both backends
                s_login = client.post(
                    f"{studio_url}/api/v1/auth/login",
                    json={"username": operator_user, "password": operator_pass},
                )
                assert s_login.status_code == 200, s_login.text
                studio_jwt = s_login.json()["access_token"]
                s_headers = {"Authorization": f"Bearer {studio_jwt}"}

                y_login = client.post(
                    f"{yt_url}/api/v1/auth/login",
                    json={"username": operator_user, "password": operator_pass},
                )
                assert y_login.status_code == 200, y_login.text
                yt_jwt = y_login.json()["access_token"]
                y_headers = {"Authorization": f"Bearer {yt_jwt}"}

                # c) Capabilities & providers honesty
                print("[3/6] Verifying honest capabilities & AI provider status...")
                s_caps = client.get(f"{studio_url}/api/v1/system/capabilities")
                assert s_caps.status_code == 200
                assert s_caps.json()["auth_required"] is True
                s_provs = client.get(f"{studio_url}/api/v1/system/providers", headers=s_headers)
                assert s_provs.status_code == 200
                prov_map = {p["provider_id"]: p["status"] for p in s_provs.json()}
                assert prov_map["mock-dev"] == "DEV_MOCK"
                assert prov_map["gemini"] == "CREDENTIALS_REQUIRED"
                assert prov_map["external-gpu-video"] == "EXTERNAL_GPU_REQUIRED"

                y_caps = client.get(f"{yt_url}/api/v1/system/capabilities")
                assert y_caps.status_code == 200
                assert y_caps.json()["live_youtube_allowed"] is False

                # d) Studio project creation -> inline scene edit -> workflow pause -> approve -> resume/complete
                print("[4/6] Verifying Studio blueprint -> inline scene edit -> resumable workflow...")
                bp = client.post(
                    f"{studio_url}/api/v1/creative/blueprints",
                    headers=s_headers,
                    json={
                        "project_title": "Smoke Orbital Echo",
                        "prompt": "Orbital relay engineer tracks an impossible pulsar pattern across Saturn.",
                        "target_format": "short_film",
                        "target_duration_seconds": 45,
                    },
                )
                assert bp.status_code == 201, bp.text
                scene_db = bp.json()["scene_database"]
                pid = scene_db["manifest"]["project_id"]
                sid = scene_db["scenes"][0]["scene_id"]

                edited = client.put(
                    f"{studio_url}/api/v1/creative/projects/{pid}/scenes/{sid}",
                    headers=s_headers,
                    json={"title": "Smoke Edited Scene"},
                )
                assert edited.status_code == 200
                assert edited.json()["scenes"][0]["title"] == "Smoke Edited Scene"

                wf = client.post(
                    f"{studio_url}/api/v1/workflows",
                    headers=s_headers,
                    json={
                        "name": "Smoke Resumable Flow",
                        "description": "Pause & approve smoke test",
                        "nodes": [
                            {"id": "n1", "type": "trigger", "label": "Trigger", "position": {"x": 20, "y": 20}, "config": {"prompt": "Orbital beacon verification run."}},
                            {"id": "n2", "type": "creative_blueprint", "label": "Blueprint", "position": {"x": 220, "y": 20}, "config": {"project_title": "Smoke WF", "duration": 20}},
                            {"id": "n3", "type": "approval_gate", "label": "Gate", "position": {"x": 420, "y": 20}, "config": {}},
                            {"id": "n4", "type": "analytics", "label": "Analytics", "position": {"x": 620, "y": 20}, "config": {}},
                        ],
                        "edges": [
                            {"id": "e1", "source": "n1", "target": "n2"},
                            {"id": "e2", "source": "n2", "target": "n3"},
                            {"id": "e3", "source": "n3", "target": "n4"},
                        ],
                    },
                )
                assert wf.status_code == 201
                wf_id = wf.json()["workflow_id"]
                run = client.post(f"{studio_url}/api/v1/workflows/{wf_id}/runs", headers=s_headers, json={})
                assert run.status_code == 201
                assert run.json()["status"] == "AWAITING_APPROVAL"
                run_id = run.json()["run_id"]

                approved = client.post(
                    f"{studio_url}/api/v1/workflows/runs/{run_id}/approve-step/n3",
                    headers=s_headers,
                    json={"approved": True, "reviewer": operator_user, "notes": "Smoke approve"},
                )
                assert approved.status_code == 200
                assert approved.json()["status"] == "COMPLETED"

                # e) YouTube Manager sandbox channel -> strategy -> cross-service Studio delegation -> approval gate
                print("[5/6] Verifying YouTube sandbox channel -> strategy -> cross-service Studio bundle...")
                oauth_start = client.post(
                    f"{yt_url}/api/v1/youtube/channels/connect/start",
                    headers=y_headers,
                    json={"channel_hint": "@smoke_scifi"},
                )
                assert oauth_start.status_code == 200
                ch_cb = client.post(
                    f"{yt_url}/api/v1/youtube/channels/connect/callback",
                    headers=y_headers,
                    json={
                        "code": "smoke_oauth_code",
                        "state": oauth_start.json()["state"],
                        "channel_id": "UC_SMOKE_01",
                        "channel_title": "Smoke Sci-Fi",
                        "handle": "@smoke_scifi",
                        "live_publish_allowed": False,
                    },
                )
                assert ch_cb.status_code == 201

                strat = client.post(
                    f"{yt_url}/api/v1/strategy/generate",
                    headers=y_headers,
                    json={"seed_domain": "hard sci-fi pulsar mystery", "target_duration_seconds": 24},
                )
                assert strat.status_code == 201
                strategy_id = strat.json()["strategy"]["strategy_id"]

                staged = client.post(
                    f"{yt_url}/api/v1/console/channels/UC_SMOKE_01/produce-and-stage",
                    headers=y_headers,
                    json={
                        "strategy_id": strategy_id,
                        "desired_privacy": "private",
                        "reviewer": operator_user,
                    },
                )
                assert staged.status_code == 201, staged.text
                assert staged.json()["approval_request"]["status"] == "PENDING"

                # f) Next.js web routes return HTTP 200
                print("[6/6] Verifying all 8 Next.js Web OS routes return HTTP 200...")
                routes = [
                    "/command-center",
                    "/studio",
                    "/youtube",
                    "/agents",
                    "/research",
                    "/library",
                    "/design-studio",
                    "/settings",
                ]
                for route in routes:
                    page_resp = client.get(f"{web_url}{route}")
                    assert page_resp.status_code == 200, f"{route} returned {page_resp.status_code}"

            print("SUCCESS: Full production-mode E2E smoke test passed across Studio, YouTube Manager, and Web OS!")
            return 0
        finally:
            for p in reversed(procs):
                _terminate_proc(p)


if __name__ == "__main__":
    raise SystemExit(main())
