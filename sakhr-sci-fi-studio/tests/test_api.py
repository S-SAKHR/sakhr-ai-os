"""FastAPI integration tests for sakhr-sci-fi-studio."""

from fastapi.testclient import TestClient

from api.app import create_app
from core.config import StudioSettings


def test_studio_api_endpoints(studio_settings: StudioSettings) -> None:
    app = create_app(settings=studio_settings)
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["service"] == "sakhr-sci-fi-studio"

    models = client.get("/api/v1/models")
    assert models.status_code == 200
    assert any(m["model_id"] == "sakhr-deterministic-mock-v1" for m in models.json())

    # Direct creative blueprint generation
    bp_resp = client.post(
        "/api/v1/creative/blueprints",
        json={
            "project_title": "Helios Drift",
            "prompt": "Two solar sail navigators face a sudden coronal mass ejection.",
            "target_format": "short_film",
            "target_duration_seconds": 60,
        },
    )
    assert bp_resp.status_code == 201
    bp_data = bp_resp.json()
    project_id = bp_data["scene_database"]["manifest"]["project_id"]

    fetch_db = client.get(f"/api/v1/creative/projects/{project_id}/scene-db")
    assert fetch_db.status_code == 200
    assert fetch_db.json()["manifest"]["title"] == "Helios Drift"

    # Approval-gated production job submission
    job_payload = {
        "idempotency_key": "api-test-job-0001",
        "project_title": "Helios Drift Job",
        "prompt": "Two solar sail navigators face a sudden coronal mass ejection near Mercury.",
        "require_human_approval": True,
    }
    submit_resp = client.post(
        "/api/v1/jobs",
        json=job_payload,
        headers={"Idempotency-Key": "api-test-job-0001"},
    )
    assert submit_resp.status_code == 202
    job_data = submit_resp.json()
    assert job_data["state"] == "AWAITING_APPROVAL"
    job_id = job_data["job_id"]

    # Header mismatch returns 400
    mismatch_resp = client.post(
        "/api/v1/jobs",
        json=job_payload,
        headers={"Idempotency-Key": "wrong-header-key"},
    )
    assert mismatch_resp.status_code == 400

    # Approve job -> runs pipeline -> COMPLETED
    approve_resp = client.post(
        f"/api/v1/jobs/{job_id}/approve",
        json={"approved": True, "reviewer": "studio_director", "decision_notes": "Proceed"},
    )
    assert approve_resp.status_code == 200
    completed = approve_resp.json()
    assert completed["state"] == "COMPLETED"
    assert completed["project_id"] is not None
