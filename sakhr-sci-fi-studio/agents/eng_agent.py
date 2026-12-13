"""Sandboxed SoftwareEngineeringAgent with approval-hash-gated patch application."""

from __future__ import annotations

import difflib
import hashlib
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import (
    AgentRunRecord,
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    new_id,
    utc_now,
)
from core.sandbox_guard import SandboxGuard, SandboxViolationError
from memory.base import AbstractStudioRepository


class PatchApprovalError(PermissionError):
    """Raised when applying a code patch lacks a verified, matching, non-expired approval."""


class CodePatchProposal(BaseModel):
    """Structured code change proposal audited before any write occurs."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(default_factory=lambda: new_id("patch"))
    target_path: str
    unified_diff: str
    proposed_content: str
    rationale: str = Field(..., min_length=5, max_length=600)
    risk_level: str = Field(default="low", pattern="^(low|medium|high)$")
    proposal_hash: str
    approval_id: str | None = None
    status: str = Field(default="AWAITING_APPROVAL")
    created_at: datetime = Field(default_factory=utc_now)


class TestRunResult(BaseModel):
    """Bounded pytest execution result returned by SoftwareEngineeringAgent."""

    model_config = ConfigDict(extra="forbid")

    returncode: int
    passed: bool
    stdout: str
    stderr: str


def compute_proposal_hash(target_path: str, unified_diff: str, proposed_content: str) -> str:
    """Compute canonical SHA-256 hash binding path, diff, and exact file content."""
    payload = f"{target_path}\n{unified_diff}\n{proposed_content}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class SoftwareEngineeringAgent:
    """Controlled repo inspection, diff proposal, test runner, and approval-gated patcher."""

    name = "SoftwareEngineeringAgent"

    def __init__(
        self,
        *,
        guard: SandboxGuard,
        repository: AbstractStudioRepository,
        approval_ttl_hours: int = 24,
    ) -> None:
        self.guard = guard
        self.repository = repository
        self.approval_ttl_hours = approval_ttl_hours

    def inspect_repo(self, rel_dir: str = ".") -> list[str]:
        """Return allow-listed repository tree paths."""
        return self.guard.safe_list_tree(rel_dir)

    def read_source(self, rel_path: str) -> str:
        """Read an allow-listed source file inside the sandbox."""
        return self.guard.safe_read_file(rel_path)

    def propose_patch(
        self,
        *,
        target_path: str,
        new_content: str,
        rationale: str,
        risk_level: str = "low",
        requested_by: str = "SoftwareEngineeringAgent",
    ) -> tuple[CodePatchProposal, ApprovalRequest]:
        """Generate a unified diff proposal + approval gate without modifying disk."""
        resolved = self.guard.validate_path(target_path)
        canonical_rel = str(resolved.relative_to(self.guard.repo_root))
        existing_content = resolved.read_text(encoding="utf-8") if resolved.exists() else ""

        diff_lines = list(
            difflib.unified_diff(
                existing_content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{canonical_rel}",
                tofile=f"b/{canonical_rel}",
            )
        )
        unified_diff = "".join(diff_lines)
        proposal_hash = compute_proposal_hash(canonical_rel, unified_diff, new_content)

        proposal = CodePatchProposal(
            target_path=canonical_rel,
            unified_diff=unified_diff,
            proposed_content=new_content,
            rationale=rationale,
            risk_level=risk_level,
            proposal_hash=proposal_hash,
            status="AWAITING_APPROVAL",
        )
        approval = ApprovalRequest(
            job_id=proposal.proposal_id,
            stage="code_patch_apply",
            requested_action=(
                f"Apply patch {proposal.proposal_id} to {canonical_rel} "
                f"(hash={proposal_hash[:16]}...)"
            )[:300],
            reason=f"sha256={proposal_hash} | {rationale}"[:500],
            requested_by=requested_by,
            expires_at=utc_now() + timedelta(hours=self.approval_ttl_hours),
        )
        proposal.approval_id = approval.approval_id

        self.repository.save_approval(approval)
        if hasattr(self.repository, "save_patch_proposal"):
            self.repository.save_patch_proposal(
                proposal_id=proposal.proposal_id,
                target_path=proposal.target_path,
                proposal_hash=proposal.proposal_hash,
                approval_id=approval.approval_id,
                status=proposal.status,
                proposal_json=proposal.model_dump_json(),
                created_at=proposal.created_at.isoformat(),
            )
        self.repository.record_agent_run(
            AgentRunRecord(
                job_id=proposal.proposal_id,
                agent_name=self.name,
                stage="propose_patch",
                status="awaiting_approval",
                summary=f"Proposed patch for {canonical_rel} ({risk_level})",
            )
        )
        return proposal, approval

    def record_patch_approval(
        self,
        proposal_id: str,
        decision: ApprovalDecision,
        *,
        expires_at: datetime | None = None,
    ) -> ApprovalRequest:
        """Record a human approval or rejection for a pending code patch proposal."""
        if not decision.reviewer or decision.reviewer in {"anonymous", "bot", "auto"}:
            raise PatchApprovalError("Reviewer must be an identified human operator.")
        row = (
            self.repository.get_patch_proposal(proposal_id)
            if hasattr(self.repository, "get_patch_proposal")
            else None
        )
        if row is None:
            raise KeyError(f"CodePatchProposal '{proposal_id}' not found.")
        proposal = CodePatchProposal.model_validate_json(row["proposal_json"])
        if not proposal.approval_id:
            raise PatchApprovalError("Proposal has no bound approval_id.")
        approval = self.repository.get_approval(proposal.approval_id)
        if approval is None:
            raise KeyError(f"Approval '{proposal.approval_id}' not found.")

        approval.reviewer = decision.reviewer
        approval.decision_notes = decision.decision_notes
        approval.decided_at = utc_now()
        approval.status = ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED
        if expires_at is not None:
            approval.expires_at = expires_at
        self.repository.save_approval(approval)

        proposal.status = "APPROVED" if decision.approved else "REJECTED"
        self.repository.save_patch_proposal(
            proposal_id=proposal.proposal_id,
            target_path=proposal.target_path,
            proposal_hash=proposal.proposal_hash,
            approval_id=approval.approval_id,
            status=proposal.status,
            proposal_json=proposal.model_dump_json(),
            created_at=proposal.created_at.isoformat(),
        )
        return approval

    def apply_patch(
        self,
        proposal_id: str,
        *,
        expected_hash: str | None = None,
    ) -> CodePatchProposal:
        """Apply a patch ONLY if backed by a matching, non-expired APPROVED ApprovalRequest."""
        row = (
            self.repository.get_patch_proposal(proposal_id)
            if hasattr(self.repository, "get_patch_proposal")
            else None
        )
        if row is None:
            raise KeyError(f"CodePatchProposal '{proposal_id}' not found.")
        proposal = CodePatchProposal.model_validate_json(row["proposal_json"])

        recomputed = compute_proposal_hash(
            proposal.target_path,
            proposal.unified_diff,
            proposal.proposed_content,
        )
        if recomputed != proposal.proposal_hash:
            raise PatchApprovalError("Proposal hash integrity mismatch.")
        if expected_hash is not None and expected_hash != proposal.proposal_hash:
            raise PatchApprovalError("Expected proposal_hash does not match stored proposal.")

        if not proposal.approval_id:
            raise PatchApprovalError("Proposal has no associated ApprovalRequest.")
        approval = self.repository.get_approval(proposal.approval_id)
        if approval is None or approval.status != ApprovalStatus.APPROVED:
            raise PatchApprovalError(
                f"Patch '{proposal_id}' requires an APPROVED ApprovalRequest before writing."
            )
        if approval.job_id != proposal.proposal_id or f"sha256={proposal.proposal_hash}" not in approval.reason:
            raise PatchApprovalError("ApprovalRequest does not match exact proposal_hash.")
        if not approval.reviewer or approval.reviewer in {"anonymous", "bot", "auto"}:
            raise PatchApprovalError("Invalid reviewer on ApprovalRequest.")
        if approval.expires_at is not None:
            exp = (
                approval.expires_at
                if approval.expires_at.tzinfo is not None
                else approval.expires_at.replace(tzinfo=timezone.utc)
            )
            if utc_now() > exp:
                raise PatchApprovalError("ApprovalRequest for patch has expired.")

        self.guard.safe_write_file(proposal.target_path, proposal.proposed_content)
        proposal.status = "APPLIED"
        self.repository.save_patch_proposal(
            proposal_id=proposal.proposal_id,
            target_path=proposal.target_path,
            proposal_hash=proposal.proposal_hash,
            approval_id=approval.approval_id,
            status=proposal.status,
            proposal_json=proposal.model_dump_json(),
            created_at=proposal.created_at.isoformat(),
        )
        self.repository.record_agent_run(
            AgentRunRecord(
                job_id=proposal.proposal_id,
                agent_name=self.name,
                stage="apply_patch",
                status="completed",
                summary=f"Applied approved patch to {proposal.target_path}",
            )
        )
        return proposal

    def run_tests(
        self,
        test_paths: list[str] | None = None,
        *,
        timeout_seconds: float = 30.0,
    ) -> TestRunResult:
        """Execute bounded pytest run via SandboxGuard."""
        args = ["-q", *(test_paths or [])]
        proc = self.guard.run_allowed_command(
            "pytest",
            args=args,
            timeout_seconds=timeout_seconds,
        )
        result = TestRunResult(
            returncode=proc.returncode,
            passed=proc.returncode == 0,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
        self.repository.record_agent_run(
            AgentRunRecord(
                agent_name=self.name,
                stage="run_tests",
                status="completed" if result.passed else "failed",
                summary=f"pytest returncode={result.returncode}",
            )
        )
        return result
