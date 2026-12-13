"""Unit tests for AsyncProductionClient and ProductionClient contract enforcement."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    JobState,
    ProductionJobRequest,
    TargetFormat,
)
from production_client.client import AsyncProductionClient, ProductionClient
from production_client.exceptions import HumanApprovalRequiredError, StudioApiError


def _sample_strategy() -> ContentStrategyBrief:
    return ContentStrategyBrief(
        strategy_id="strat_unit_01",
        working_title="Ganymede Telemetry",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=90,
        audience_hook="A signal arrives three seconds before it was sent.",
        thumbnail_concept="Jupiter eclipsing a relay dish in amber light.",
        studio_prompt="Create a grounded sci-fi short about causal telemetry anomalies.",
        tags=["scifi", "ganymede"],
        requires_human_approval=True,
    )


def _approved_gate() -> ApprovalRequest:
    return ApprovalRequest(
        approval_id="appr_unit_01",
        job_id="strat_unit_01",
        stage="youtube_strategy_dispatch",
        requested_action="Dispatch job",
        reason="Human gate",
        status=ApprovalStatus.APPROVED,
        reviewer="human_editor",
    )


def _job_status_json(job_id: str, idempotency_key: str, state: str = "AWAITING_APPROVAL") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "schema_version": "1.0.0",
        "job_id": job_id,
        "idempotency_key": idempotency_key,
        "project_id": "proj_123" if state == "COMPLETED" else None,
        "state": state,
        "current_stage": state.lower(),
        "attempt_count": 1 if state == "COMPLETED" else 0,
        "max_attempts": 3,
        "requires_approval": True,
        "pending_approval": None,
        "error_message": None,
        "scene_database_path": "/tmp/proj_123.scene_db.json" if state == "COMPLETED" else None,
        "history": [],
        "created_at": now,
        "updated_at": now,
    }


async def test_async_client_enforces_approval_gate_and_idempotency() -> None:
    captured_headers: dict[str, str] = {}
    captured_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/jobs":
            captured_headers.update(dict(request.headers))
            captured_body.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                202,
                json=_job_status_json("job_async_01", captured_body["idempotency_key"]),
            )
        if request.method == "POST" and request.url.path == "/api/v1/jobs/job_async_01/approve":
            return httpx.Response(
                200,
                json=_job_status_json("job_async_01", "idem-1", state="COMPLETED"),
            )
        if request.method == "GET" and request.url.path == "/api/v1/creative/projects/proj_123/scene-db":
            return httpx.Response(200, json={"manifest": {"project_id": "proj_123"}})
        return httpx.Response(404, json={"detail": "Not found"})

    client = AsyncProductionClient(
        base_url="http://studio.local",
        transport=httpx.MockTransport(handler),
    )

    strategy = _sample_strategy()
    # Unapproved dispatch must fail
    with pytest.raises(HumanApprovalRequiredError):
        await client.submit_strategy(strategy, approval=None)

    pending = ApprovalRequest(
        job_id=strategy.strategy_id,
        stage="dispatch",
        requested_action="Dispatch",
        reason="Need review",
        status=ApprovalStatus.PENDING,
    )
    with pytest.raises(HumanApprovalRequiredError):
        await client.submit_strategy(strategy, approval=pending)

    # Approved dispatch sends Idempotency-Key header + payload
    status = await client.submit_strategy(
        strategy,
        approval=_approved_gate(),
        idempotency_key="ym-custom-idem-01",
    )
    assert status.job_id == "job_async_01"
    assert status.state == JobState.AWAITING_APPROVAL
    assert captured_headers.get("idempotency-key") == "ym-custom-idem-01"
    assert captured_body["idempotency_key"] == "ym-custom-idem-01"

    completed = await client.approve_job(
        "job_async_01",
        ApprovalDecision(approved=True, reviewer="studio_lead"),
    )
    assert completed.state == JobState.COMPLETED
    scene_db = await client.get_scene_database("proj_123")
    assert scene_db["manifest"]["project_id"] == "proj_123"


def test_sync_client_and_error_handling() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/jobs":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(202, json=_job_status_json("job_sync_01", body["idempotency_key"]))
        if request.method == "GET" and request.url.path == "/api/v1/jobs/missing":
            return httpx.Response(404, json={"detail": "Job 'missing' not found."})
        return httpx.Response(500, json={"detail": "Unexpected"})

    sync_client = ProductionClient(
        base_url="http://studio.local",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(HumanApprovalRequiredError):
        sync_client.submit_job(
            ProductionJobRequest(
                idempotency_key="bypass-attempt-01",
                project_title="Bypass",
                prompt="Attempt to disable human approval without pre_approved_by.",
                require_human_approval=False,
            )
        )

    status = sync_client.submit_strategy(
        _sample_strategy(),
        approval=_approved_gate(),
        idempotency_key="ym-sync-idem-01",
    )
    assert status.job_id == "job_sync_01"

    with pytest.raises(StudioApiError) as exc_info:
        sync_client.get_job_status("missing")
    assert exc_info.value.status_code == 404
