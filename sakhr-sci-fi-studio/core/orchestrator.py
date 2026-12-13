"""Deterministic production orchestrator with retries, backoff, and approval gates."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    JobState,
    JobStateTransition,
    ProductionJobRequest,
    ProductionJobStatus,
    utc_now,
)
from core.logging import get_logger, log_event
from memory.repository import StudioRepository


class OrchestratorError(Exception):
    """Base error for orchestrator operations."""


class InvalidStateTransitionError(OrchestratorError):
    """Raised when an invalid state transition is attempted."""


class NonRetryableExecutionError(OrchestratorError):
    """Raised when an error should immediately fail without retries."""


class PermissionDeniedError(OrchestratorError):
    """Raised when an actor lacks permission for a requested operation."""


class JobNotFoundError(OrchestratorError):
    """Raised when a job cannot be found in the repository."""


ALLOWED_TRANSITIONS: dict[JobState | None, set[JobState]] = {
    None: {JobState.QUEUED},
    JobState.QUEUED: {JobState.RUNNING, JobState.AWAITING_APPROVAL, JobState.FAILED},
    JobState.AWAITING_APPROVAL: {JobState.RUNNING, JobState.FAILED},
    JobState.RUNNING: {JobState.COMPLETED, JobState.FAILED, JobState.AWAITING_APPROVAL},
    JobState.COMPLETED: set(),
    JobState.FAILED: set(),
}


@dataclass(frozen=True)
class ExecutionResult:
    """Outcome returned by a registered job execution handler."""

    project_id: str
    scene_database_path: str


JobHandler = Callable[[ProductionJobRequest, ProductionJobStatus], Awaitable[ExecutionResult]]


class PermissionPolicy:
    """Explicit permission guard for job submission and approval resolution."""

    def __init__(
        self,
        allowed_submitters: set[str] | None = None,
        allowed_reviewers: set[str] | None = None,
    ) -> None:
        self.allowed_submitters = allowed_submitters
        self.allowed_reviewers = allowed_reviewers

    def check_submit(self, actor: str) -> None:
        if not actor or not actor.strip():
            raise PermissionDeniedError("Submitter identity must not be empty.")
        if self.allowed_submitters is not None and actor not in self.allowed_submitters:
            raise PermissionDeniedError(f"Actor '{actor}' is not permitted to submit jobs.")

    def check_approve(self, reviewer: str) -> None:
        if not reviewer or not reviewer.strip():
            raise PermissionDeniedError("Reviewer identity must not be empty.")
        if reviewer in {"anonymous", "bot", "auto"}:
            raise PermissionDeniedError(
                f"Reviewer '{reviewer}' cannot bypass human approval gates."
            )
        if self.allowed_reviewers is not None and reviewer not in self.allowed_reviewers:
            raise PermissionDeniedError(f"Reviewer '{reviewer}' is not authorized to approve jobs.")


class ProductionOrchestrator:
    """Manages deterministic job lifecycles, retries with backoff, and approval gates."""

    def __init__(
        self,
        repository: StudioRepository,
        handler: JobHandler,
        max_attempts: int = 3,
        base_delay_seconds: float = 0.05,
        permission_policy: PermissionPolicy | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be >= 0")

        self.repository = repository
        self.handler = handler
        self.max_attempts = max_attempts
        self.base_delay_seconds = base_delay_seconds
        self.permission_policy = permission_policy or PermissionPolicy()
        self.logger = logger or get_logger("sakhr.studio.orchestrator")

    def _transition(
        self,
        status: ProductionJobStatus,
        to_state: JobState,
        stage: str,
        reason: str,
    ) -> ProductionJobStatus:
        from_state = status.state if status.history else None
        if status.history and to_state not in ALLOWED_TRANSITIONS[status.state]:
            raise InvalidStateTransitionError(
                f"Illegal transition for job {status.job_id}: {status.state.value} -> {to_state.value}"
            )
        if not status.history and to_state not in ALLOWED_TRANSITIONS[None]:
            raise InvalidStateTransitionError(
                f"Illegal initial state for job {status.job_id}: {to_state.value}"
            )

        now = utc_now()
        status.history.append(
            JobStateTransition(
                from_state=from_state,
                to_state=to_state,
                stage=stage,
                reason=reason,
                timestamp=now,
            )
        )
        status.state = to_state
        status.current_stage = stage
        status.updated_at = now
        return status

    def submit_job(self, request: ProductionJobRequest) -> ProductionJobStatus:
        """Create a queued job idempotently and enforce submission permissions."""
        self.permission_policy.check_submit(request.requested_by)

        existing = self.repository.get_job_by_idempotency_key(request.idempotency_key)
        if existing is not None:
            log_event(
                self.logger,
                logging.INFO,
                "job_submission_idempotent_hit",
                job_id=existing.job_id,
                idempotency_key=request.idempotency_key,
                state=existing.state.value,
            )
            return existing

        requires_approval = request.require_human_approval and not bool(request.pre_approved_by)
        if request.pre_approved_by:
            self.permission_policy.check_approve(request.pre_approved_by)

        status = ProductionJobStatus(
            idempotency_key=request.idempotency_key,
            max_attempts=self.max_attempts,
            requires_approval=requires_approval,
        )
        self._transition(
            status,
            JobState.QUEUED,
            stage="queued",
            reason=f"Job accepted from {request.requested_by}",
        )
        self.repository.save_job(status, request=request)
        log_event(
            self.logger,
            logging.INFO,
            "job_queued",
            job_id=status.job_id,
            idempotency_key=request.idempotency_key,
            requires_approval=requires_approval,
        )
        return status

    def get_job(self, job_id: str) -> ProductionJobStatus:
        """Fetch job status or raise JobNotFoundError."""
        status = self.repository.get_job(job_id)
        if status is None:
            raise JobNotFoundError(f"Job '{job_id}' not found.")
        return status

    async def execute_job(self, job_id: str) -> ProductionJobStatus:
        """Run a queued job through approval checks, retries, and terminal transition."""
        status = self.get_job(job_id)
        request = self.repository.get_job_request(job_id)
        if request is None:
            raise NonRetryableExecutionError(f"Missing request payload for job '{job_id}'.")

        if status.state in {JobState.COMPLETED, JobState.FAILED, JobState.AWAITING_APPROVAL}:
            return status

        if status.requires_approval and (
            status.pending_approval is None
            or status.pending_approval.status != ApprovalStatus.APPROVED
        ):
            approval = ApprovalRequest(
                job_id=status.job_id,
                stage="pre_production_gate",
                requested_action=f"Generate sci-fi blueprint & SceneDB for '{request.project_title}'",
                reason="Human approval required before executing creative production pipeline.",
                requested_by=request.requested_by,
            )
            status.pending_approval = approval
            self._transition(
                status,
                JobState.AWAITING_APPROVAL,
                stage="awaiting_approval",
                reason="Paused at human approval gate prior to execution.",
            )
            self.repository.save_job(status)
            log_event(
                self.logger,
                logging.INFO,
                "job_awaiting_approval",
                job_id=status.job_id,
                approval_id=approval.approval_id,
            )
            return status

        return await self._run_with_retries(status, request)

    async def resolve_approval(
        self,
        job_id: str,
        decision: ApprovalDecision,
    ) -> ProductionJobStatus:
        """Apply human approval or rejection and resume execution when approved."""
        self.permission_policy.check_approve(decision.reviewer)
        status = self.get_job(job_id)
        request = self.repository.get_job_request(job_id)
        if request is None:
            raise NonRetryableExecutionError(f"Missing request payload for job '{job_id}'.")

        if status.state != JobState.AWAITING_APPROVAL or status.pending_approval is None:
            raise InvalidStateTransitionError(
                f"Job '{job_id}' is not awaiting approval (current state: {status.state.value})."
            )

        approval = status.pending_approval
        approval.reviewer = decision.reviewer
        approval.decision_notes = decision.decision_notes
        approval.decided_at = utc_now()

        if not decision.approved:
            approval.status = ApprovalStatus.REJECTED
            status.error_message = f"Rejected by {decision.reviewer}: {decision.decision_notes or 'No notes provided.'}"
            self._transition(
                status,
                JobState.FAILED,
                stage="approval_rejected",
                reason=f"Approval rejected by {decision.reviewer}",
            )
            self.repository.save_job(status)
            log_event(
                self.logger,
                logging.WARNING,
                "job_approval_rejected",
                job_id=status.job_id,
                approval_id=approval.approval_id,
                reviewer=decision.reviewer,
            )
            return status

        approval.status = ApprovalStatus.APPROVED
        self.repository.save_job(status)
        log_event(
            self.logger,
            logging.INFO,
            "job_approved",
            job_id=status.job_id,
            approval_id=approval.approval_id,
            reviewer=decision.reviewer,
        )
        return await self._run_with_retries(status, request)

    async def _run_with_retries(
        self,
        status: ProductionJobStatus,
        request: ProductionJobRequest,
    ) -> ProductionJobStatus:
        self._transition(
            status,
            JobState.RUNNING,
            stage="creative_pipeline",
            reason="Starting creative production execution",
        )
        self.repository.save_job(status)

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            status.attempt_count = attempt
            status.updated_at = utc_now()
            self.repository.save_job(status)

            log_event(
                self.logger,
                logging.INFO,
                "job_attempt_started",
                job_id=status.job_id,
                attempt=attempt,
                max_attempts=self.max_attempts,
            )
            try:
                result = await self.handler(request, status)
                status.project_id = result.project_id
                status.scene_database_path = result.scene_database_path
                status.error_message = None
                self._transition(
                    status,
                    JobState.COMPLETED,
                    stage="completed",
                    reason=f"Completed on attempt {attempt}",
                )
                self.repository.save_job(status)
                log_event(
                    self.logger,
                    logging.INFO,
                    "job_completed",
                    job_id=status.job_id,
                    project_id=result.project_id,
                    attempt=attempt,
                )
                return status
            except NonRetryableExecutionError as exc:
                last_error = exc
                log_event(
                    self.logger,
                    logging.ERROR,
                    "job_non_retryable_failure",
                    job_id=status.job_id,
                    attempt=attempt,
                    error=str(exc),
                )
                break
            except Exception as exc:
                last_error = exc
                log_event(
                    self.logger,
                    logging.WARNING,
                    "job_attempt_failed",
                    job_id=status.job_id,
                    attempt=attempt,
                    max_attempts=self.max_attempts,
                    error=str(exc),
                )
                if attempt < self.max_attempts and self.base_delay_seconds > 0:
                    delay = self.base_delay_seconds * (2 ** (attempt - 1))
                    await asyncio.sleep(delay)

        status.error_message = str(last_error) if last_error else "Unknown execution failure"
        self._transition(
            status,
            JobState.FAILED,
            stage="failed",
            reason=f"Failed after {status.attempt_count} attempt(s): {status.error_message}",
        )
        self.repository.save_job(status)
        log_event(
            self.logger,
            logging.ERROR,
            "job_failed",
            job_id=status.job_id,
            attempts=status.attempt_count,
            error=status.error_message,
        )
        return status
