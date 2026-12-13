"""FastAPI API tests for sakhr-youtube-manager."""

from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from api.app import create_app
from core.config import ManagerSettings
from production_client.client import AsyncProductionClient


def test_manager_api_strategy_approval_and_dispatch(manager_settings: ManagerSettings) -> None:
    def studio_transport(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/jobs":
            now = datetime.now(timezone.utc).isoformat()
            return httpx.Response(
                202,
                json={
                    "schema_version": "1.0.0",
                    "job_id": "job_api_01",
                    "idempotency_key": request.headers["idempotency-key"],
                    "project_id": None,
                    "state": "AWAITING_APPROVAL",
                    "current_stage": "awaiting_approval",
                    "attempt_count": 0,
                    "max_attempts": 3,
                    "requires_approval": True,
                    "pending_approval": None,
                    "error_message": None,
                    "scene_database_path": None,
                    "history": [],
                    "created_at": now,
                    "updated_at": now,
                },
            )
        return httpx.Response(404, json={"detail": "Not found"})

    prod_client = AsyncProductionClient(
        base_url="http://studio.local",
        transport=httpx.MockTransport(studio_transport),
    )
    app = create_app(settings=manager_settings, production_client=prod_client)
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["service"] == "sakhr-youtube-manager"

    gen = client.post(
        "/api/v1/strategy/generate",
        json={"seed_domain": "hard sci-fi lunar survival", "target_duration_seconds": 60},
    )
    assert gen.status_code == 201
    gen_data = gen.json()
    strategy_id = gen_data["strategy"]["strategy_id"]
    approval_id = gen_data["approval_gate"]["approval_id"]

    # Dispatch before human approval -> 403
    blocked = client.post(
        "/api/v1/production/dispatch",
        json={"strategy_id": strategy_id, "approval_id": approval_id},
    )
    assert blocked.status_code == 403

    # Approve strategy gate
    approved = client.post(
        f"/api/v1/strategy/approvals/{approval_id}",
        json={"approved": True, "reviewer": "channel_director", "decision_notes": "Ship"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    # Dispatch after approval -> 202
    dispatched = client.post(
        "/api/v1/production/dispatch",
        json={"strategy_id": strategy_id, "approval_id": approval_id},
    )
    assert dispatched.status_code == 202
    assert dispatched.json()["job_id"] == "job_api_01"
