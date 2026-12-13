"""Unit tests for ProductionOrchestrator state machine, retries, permissions, and logging."""

import json
import logging
from io import StringIO
from pathlib import Path

import pytest

from core.contracts import (
    ApprovalDecision,
    ApprovalStatus,
    JobState,
    ProductionJobRequest,
    ProductionJobStatus,
)
from core.logging import JsonFormatter
from core.orchestrator import (
    ExecutionResult,
    InvalidStateTransitionError,
    NonRetryableExecutionError,
    PermissionDeniedError,
    PermissionPolicy,
    ProductionOrchestrator,
)
from memory.repository import StudioRepository


def _build_logger(stream: StringIO) -> logging.Logger:
    logger = logging.getLogger(f"test.orchestrator.{id(stream)}")
    logger.handlers.clear()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def _request(
    *,
    key: str = "idem-key-0001",
    require_approval: bool = True,
    pre_approved_by: str | None = None,
    requested_by: str = "sakhr-youtube-manager",
) -> ProductionJobRequest:
    return ProductionJobRequest(
        idempotency_key=key,
        project_title="Terminator Horizon",
        prompt="An orbital relay engineer uncovers a repeating prime sequence from Ganymede.",
        require_human_approval=require_approval,
        pre_approved_by=pre_approved_by,
        requested_by=requested_by,
    )


async def test_orchestrator_approval_gate_then_completion(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    log_stream = StringIO()

    async def ok_handler(req: ProductionJobRequest, _status: ProductionJobStatus) -> ExecutionResult:
        return ExecutionResult(project_id="proj_abc123", scene_database_path="/tmp/proj.json")

    orch = ProductionOrchestrator(
        repository=repo,
        handler=ok_handler,
        base_delay_seconds=0.0,
        logger=_build_logger(log_stream),
    )

    queued = orch.submit_job(_request(require_approval=True))
    assert queued.state == JobState.QUEUED

    # Idempotent re-submission returns same job
    duplicate = orch.submit_job(_request(require_approval=True))
    assert duplicate.job_id == queued.job_id

    paused = await orch.execute_job(queued.job_id)
    assert paused.state == JobState.AWAITING_APPROVAL
    assert paused.pending_approval is not None
    assert paused.pending_approval.status == ApprovalStatus.PENDING

    completed = await orch.resolve_approval(
        queued.job_id,
        ApprovalDecision(approved=True, reviewer="lead_producer", decision_notes="Looks solid"),
    )
    assert completed.state == JobState.COMPLETED
    assert completed.project_id == "proj_abc123"
    assert completed.attempt_count == 1
    assert [t.to_state for t in completed.history] == [
        JobState.QUEUED,
        JobState.AWAITING_APPROVAL,
        JobState.RUNNING,
        JobState.COMPLETED,
    ]

    # Verify structured JSON logs
    log_lines = [json.loads(line) for line in log_stream.getvalue().strip().splitlines()]
    assert any(entry["message"] == "job_completed" and entry["job_id"] == queued.job_id for entry in log_lines)


async def test_orchestrator_approval_rejection_transitions_to_failed(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")

    async def unused_handler(_req: ProductionJobRequest, _st: ProductionJobStatus) -> ExecutionResult:
        raise AssertionError("Handler must not execute when approval is rejected")

    orch = ProductionOrchestrator(repository=repo, handler=unused_handler, base_delay_seconds=0.0)
    queued = orch.submit_job(_request(key="idem-reject-01", require_approval=True))
    await orch.execute_job(queued.job_id)

    rejected = await orch.resolve_approval(
        queued.job_id,
        ApprovalDecision(approved=False, reviewer="lead_producer", decision_notes="Off-brand premise"),
    )
    assert rejected.state == JobState.FAILED
    assert rejected.pending_approval is not None
    assert rejected.pending_approval.status == ApprovalStatus.REJECTED
    assert "Off-brand premise" in (rejected.error_message or "")

    with pytest.raises(InvalidStateTransitionError):
        await orch.resolve_approval(
            queued.job_id,
            ApprovalDecision(approved=True, reviewer="lead_producer"),
        )


async def test_orchestrator_retry_with_backoff_and_exhaustion(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    attempts = 0

    async def flaky_then_ok(_req: ProductionJobRequest, _st: ProductionJobStatus) -> ExecutionResult:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("Transient mock timeout")
        return ExecutionResult(project_id="proj_retry_ok", scene_database_path="/tmp/retry.json")

    orch = ProductionOrchestrator(
        repository=repo,
        handler=flaky_then_ok,
        max_attempts=3,
        base_delay_seconds=0.005,
    )
    queued = orch.submit_job(_request(key="idem-retry-ok", require_approval=False, pre_approved_by="producer"))
    result = await orch.execute_job(queued.job_id)
    assert result.state == JobState.COMPLETED
    assert result.attempt_count == 3

    async def always_fails(_req: ProductionJobRequest, _st: ProductionJobStatus) -> ExecutionResult:
        raise RuntimeError("Persistent failure")

    orch_fail = ProductionOrchestrator(
        repository=repo,
        handler=always_fails,
        max_attempts=2,
        base_delay_seconds=0.005,
    )
    queued_fail = orch_fail.submit_job(
        _request(key="idem-retry-fail", require_approval=False, pre_approved_by="producer")
    )
    failed = await orch_fail.execute_job(queued_fail.job_id)
    assert failed.state == JobState.FAILED
    assert failed.attempt_count == 2
    assert "Persistent failure" in (failed.error_message or "")


async def test_orchestrator_non_retryable_and_permissions(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    calls = 0

    async def non_retryable(_req: ProductionJobRequest, _st: ProductionJobStatus) -> ExecutionResult:
        nonlocal calls
        calls += 1
        raise NonRetryableExecutionError("Schema mismatch")

    policy = PermissionPolicy(
        allowed_submitters={"sakhr-youtube-manager"},
        allowed_reviewers={"human_lead"},
    )
    orch = ProductionOrchestrator(
        repository=repo,
        handler=non_retryable,
        max_attempts=3,
        base_delay_seconds=0.0,
        permission_policy=policy,
    )

    with pytest.raises(PermissionDeniedError):
        orch.submit_job(_request(key="idem-unauth", requested_by="rogue_script"))

    queued = orch.submit_job(
        _request(key="idem-nonretry", require_approval=False, pre_approved_by="human_lead")
    )
    failed = await orch.execute_job(queued.job_id)
    assert failed.state == JobState.FAILED
    assert calls == 1

    queued_2 = orch.submit_job(_request(key="idem-bad-rev", require_approval=True))
    await orch.execute_job(queued_2.job_id)
    with pytest.raises(PermissionDeniedError):
        await orch.resolve_approval(
            queued_2.job_id,
            ApprovalDecision(approved=True, reviewer="bot"),
        )
