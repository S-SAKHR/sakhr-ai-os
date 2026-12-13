"""Phases 5-8 verification tests: production auth lockdown, AIProviderRegistry, resumable workflows, and inline studio ops."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.auth import hash_password
from core.config import StudioSettings
from core.providers.base import ProviderCredentialsError, ProviderStatus
from core.providers.registry import AIProviderRegistry


def test_production_auth_lockdown_and_pbkdf2_login(tmp_path: Path) -> None:
    # Weak/default JWT secrets must fail closed at startup in production
    for weak in (None, "short", "changeme-super-secret-default-value-1234"):
        bad_cfg = StudioSettings(
            storage_dir=tmp_path / "prod_bad",
            env="production",
            jwt_secret=weak,
        )
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            create_app(settings=bad_cfg)

    strong_secret = "xK9#vQ2!mP8@zL4$rT7^wN1&bF6*dH3%jY5"
    pw_hash = hash_password("sakhr-director-pass-99", iterations=50_000)
    prod_cfg = StudioSettings(
        storage_dir=tmp_path / "prod_ok",
        env="production",
        jwt_secret=strong_secret,
        auth_bootstrap_secret="boot-secret-998877",
        operator_username="director",
        operator_password_hash=pw_hash,
    )
    app = create_app(settings=prod_cfg)
    client = TestClient(app)

    # Unauthenticated protected route fails closed in production
    assert client.get("/api/v1/models").status_code == 401

    # Bootstrap without X-Bootstrap-Secret header is forbidden (403), even if body contains secret
    no_hdr = client.post(
        "/api/v1/auth/bootstrap",
        json={"operator_id": "intruder", "bootstrap_secret": "boot-secret-998877"},
    )
    assert no_hdr.status_code == 403

    bad_hdr = client.post(
        "/api/v1/auth/bootstrap",
        headers={"X-Bootstrap-Secret": "wrong"},
        json={"operator_id": "intruder"},
    )
    assert bad_hdr.status_code == 403

    ok_hdr = client.post(
        "/api/v1/auth/bootstrap",
        headers={"X-Bootstrap-Secret": "boot-secret-998877"},
        json={"operator_id": "admin_boot", "role": "admin"},
    )
    assert ok_hdr.status_code == 200
    assert client.get(
        "/api/v1/models",
        headers={"Authorization": f"Bearer {ok_hdr.json()['access_token']}"},
    ).status_code == 200

    # Credential login rejects bad password and issues JWT for valid PBKDF2 password
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"username": "director", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/v1/auth/login",
        json={"username": "director", "password": "sakhr-director-pass-99"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["auth_mode"] == "login_pbkdf2"
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {good_login.json()['access_token']}"},
        ).json()["operator_id"]
        == "director"
    )


def test_ai_provider_registry_and_honest_health_probes(tmp_path: Path) -> None:
    no_keys_cfg = StudioSettings(storage_dir=tmp_path / "p_empty", llm_provider="mock")
    reg_empty = AIProviderRegistry(no_keys_cfg)
    by_id = {p.provider_id: p for p in reg_empty.list_providers()}

    assert by_id["mock-dev"].status == ProviderStatus.DEV_MOCK
    assert by_id["gemini"].status == ProviderStatus.CREDENTIALS_REQUIRED
    assert by_id["groq"].status == ProviderStatus.CREDENTIALS_REQUIRED
    assert by_id["openrouter"].status == ProviderStatus.CREDENTIALS_REQUIRED
    assert by_id["hf-inference-image"].status == ProviderStatus.CREDENTIALS_REQUIRED
    assert by_id["external-gpu-video"].status == ProviderStatus.EXTERNAL_GPU_REQUIRED

    strict_gemini_cfg = StudioSettings(storage_dir=tmp_path / "p_strict", llm_provider="gemini")
    with pytest.raises(ProviderCredentialsError, match="GEMINI_API_KEY"):
        AIProviderRegistry(strict_gemini_cfg).resolve_text_adapter(strict=True)

    # With Gemini & HF keys configured, test honest health probe via MockTransport
    live_cfg = StudioSettings(
        storage_dir=tmp_path / "p_live",
        llm_provider="gemini",
        gemini_api_key="gem-key-1234",
        groq_api_key="groq-key-1234",
        openrouter_api_key="or-key-1234",
        hf_api_token="hf-token-1234",
    )
    app = create_app(settings=live_cfg)

    def provider_transport(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in request.url.host:
            return httpx.Response(200, json={"models": []})
        if "huggingface.co" in request.url.host:
            return httpx.Response(401, json={"error": "invalid token"})
        return httpx.Response(200, json={"data": []})

    app.state.provider_http_transport = httpx.MockTransport(provider_transport)
    client = TestClient(app)

    gem_health = client.post("/api/v1/system/providers/gemini/health")
    assert gem_health.status_code == 200
    assert gem_health.json()["status"] == "LIVE"
    assert gem_health.json()["reachable"] is True

    hf_health = client.post("/api/v1/system/providers/hf-inference-image/health")
    assert hf_health.status_code == 200
    assert hf_health.json()["reachable"] is False

    # Unconfigured video GPU worker never fakes reachability
    gpu_health = client.post("/api/v1/system/providers/external-gpu-video/health")
    assert gpu_health.status_code == 200
    assert gpu_health.json()["status"] == "EXTERNAL_GPU_REQUIRED"
    assert gpu_health.json()["reachable"] is None


def test_resumable_workflow_pause_approve_retry_and_inline_studio(studio_settings: StudioSettings) -> None:
    app = create_app(settings=studio_settings)
    client = TestClient(app)

    # Blueprint workflow auto-seeds 9 stages
    wfs = client.get("/api/v1/workflows")
    assert wfs.status_code == 200
    assert len(wfs.json()) == 1
    assert len(wfs.json()[0]["nodes"]) == 9

    # Create DAG testing pause -> approve -> transient failure -> retry -> completion
    dag = client.post(
        "/api/v1/workflows",
        json={
            "name": "Resumable Recovery Flow",
            "description": "Tests approval pause and step retry.",
            "nodes": [
                {
                    "id": "n_trig",
                    "type": "trigger",
                    "label": "Start",
                    "position": {"x": 40, "y": 40},
                    "config": {"prompt": "Deep space recovery mission with quantum beacon."},
                },
                {
                    "id": "n_bp",
                    "type": "creative_blueprint",
                    "label": "Blueprint",
                    "position": {"x": 240, "y": 40},
                    "config": {"project_title": "Recovery Beacon", "duration": 30},
                },
                {
                    "id": "n_gate",
                    "type": "approval_gate",
                    "label": "Human Gate",
                    "position": {"x": 440, "y": 40},
                    "config": {},
                },
                {
                    "id": "n_flaky",
                    "type": "analytics",
                    "label": "Flaky Telemetry Step",
                    "position": {"x": 640, "y": 40},
                    "config": {"simulate_transient_failure": True},
                },
            ],
            "edges": [
                {"id": "e1", "source": "n_trig", "target": "n_bp"},
                {"id": "e2", "source": "n_bp", "target": "n_gate"},
                {"id": "e3", "source": "n_gate", "target": "n_flaky"},
            ],
        },
    )
    assert dag.status_code == 201
    wf_id = dag.json()["workflow_id"]

    # 1. Start run -> pauses at approval_gate
    run1 = client.post(f"/api/v1/workflows/{wf_id}/runs", json={"trigger_source": "test"})
    assert run1.status_code == 201
    r1_data = run1.json()
    run_id = r1_data["run_id"]
    assert r1_data["status"] == "AWAITING_APPROVAL"
    assert r1_data["pending_node_id"] == "n_gate"
    project_id = r1_data["output"]["project_id"]

    # 2. Approve paused gate -> advances to n_flaky -> fails cleanly
    app_res = client.post(
        f"/api/v1/workflows/runs/{run_id}/approve-step/n_gate",
        json={"approved": True, "reviewer": "director", "notes": "Proceed"},
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "FAILED"
    assert app_res.json()["node_states"]["n_flaky"] == "FAILED"

    # 3. Retry failed step -> succeeds & completes workflow
    retry_res = client.post(f"/api/v1/workflows/runs/{run_id}/retry-step/n_flaky")
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "COMPLETED"
    assert retry_res.json()["node_states"]["n_flaky"] == "COMPLETED"

    # Verify durable workflow_step_logs
    logs_res = client.get(f"/api/v1/workflows/runs/{run_id}/logs")
    assert logs_res.status_code == 200
    assert len(logs_res.json()) >= 6

    # Inline scene edit & shot reorder on the generated project
    scene_db = client.get(f"/api/v1/creative/projects/{project_id}/scene-db").json()
    scene_id = scene_db["scenes"][0]["scene_id"]
    shot_ids = [s["shot_id"] for s in scene_db["scenes"][0]["shots"]]

    edited = client.put(
        f"/api/v1/creative/projects/{project_id}/scenes/{scene_id}",
        json={"title": "Edited Orbital Scene", "screenplay_text": "INT. BRIDGE - NIGHT\nEdited script."},
    )
    assert edited.status_code == 200
    assert edited.json()["scenes"][0]["title"] == "Edited Orbital Scene"

    reversed_ids = list(reversed(shot_ids))
    reordered = client.put(
        f"/api/v1/creative/projects/{project_id}/scenes/{scene_id}/shots/reorder",
        json={"shot_ids": reversed_ids},
    )
    assert reordered.status_code == 200
    assert [s["shot_id"] for s in reordered.json()["scenes"][0]["shots"]] == reversed_ids
