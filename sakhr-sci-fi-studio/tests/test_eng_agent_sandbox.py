"""Slice 4 tests: SandboxGuard security boundaries and SoftwareEngineeringAgent."""

from datetime import timedelta
from pathlib import Path

import pytest

from agents.eng_agent import PatchApprovalError, SoftwareEngineeringAgent
from core.contracts import ApprovalDecision, utc_now
from core.sandbox_guard import SandboxGuard, SandboxViolationError
from memory.repository import StudioRepository


def _setup_temp_repo(tmp_path: Path) -> Path:
    repo_dir = tmp_path / "sandbox_repo"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "tests").mkdir(parents=True)
    (repo_dir / ".git").mkdir(parents=True)
    (repo_dir / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (repo_dir / ".env").write_text("OPENAI_API_KEY=sk-secret-do-not-read\n", encoding="utf-8")
    (repo_dir / "studio.db").write_bytes(b"SQLite format 3\x00")
    (repo_dir / "private.key").write_text("PRIVATE KEY", encoding="utf-8")
    (repo_dir / "src" / "math_ops.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_math_ops.py").write_text(
        "from src.math_ops import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    return repo_dir


def test_sandbox_guard_blocks_secrets_traversal_and_shell(tmp_path: Path) -> None:
    repo_dir = _setup_temp_repo(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")

    guard = SandboxGuard(repo_dir)

    # Read-only tree excludes .env, .git, *.db, *.key
    tree = guard.safe_list_tree()
    assert "src/math_ops.py" in tree
    assert ".env" not in tree
    assert "studio.db" not in tree
    assert "private.key" not in tree
    assert ".git/config" not in tree

    # Denylist & traversal enforcement
    with pytest.raises(SandboxViolationError):
        guard.safe_read_file(".env")
    with pytest.raises(SandboxViolationError):
        guard.safe_read_file("studio.db")
    with pytest.raises(SandboxViolationError):
        guard.safe_read_file("private.key")
    with pytest.raises(SandboxViolationError):
        guard.safe_read_file(".git/config")
    with pytest.raises(SandboxViolationError):
        guard.safe_read_file("../outside.txt")
    with pytest.raises(SandboxViolationError):
        guard.safe_write_file(".env.local", "SECRET=1")

    # Executable allow-list & shell metacharacter blocking
    with pytest.raises(SandboxViolationError):
        guard.run_allowed_command("bash", ["-c", "echo pwned"])
    with pytest.raises(SandboxViolationError):
        guard.run_allowed_command("pytest", ["tests/test_math_ops.py;rm -rf /"])


def test_eng_agent_approval_gated_patch_and_controlled_test_run(tmp_path: Path) -> None:
    repo_dir = _setup_temp_repo(tmp_path)
    storage_dir = tmp_path / "eng_storage"
    studio_repo = StudioRepository(storage_dir)
    guard = SandboxGuard(repo_dir)
    agent = SoftwareEngineeringAgent(guard=guard, repository=studio_repo)

    # Initial test run fails because add() subtracts
    before = agent.run_tests(["tests/test_math_ops.py"])
    assert before.passed is False

    # Proposing patch to .env is blocked immediately
    with pytest.raises(SandboxViolationError):
        agent.propose_patch(
            target_path=".env",
            new_content="HACKED=1\n",
            rationale="Attempt secret overwrite",
        )

    # Propose legitimate fix
    proposal, approval = agent.propose_patch(
        target_path="src/math_ops.py",
        new_content="def add(a: int, b: int) -> int:\n    return a + b\n",
        rationale="Fix add() operator from subtraction to addition.",
        risk_level="low",
    )
    assert "+    return a + b" in proposal.unified_diff

    # Unapproved apply is strictly blocked
    with pytest.raises(PatchApprovalError, match="APPROVED"):
        agent.apply_patch(proposal.proposal_id)

    # Expired approval is blocked
    agent.record_patch_approval(
        proposal.proposal_id,
        ApprovalDecision(approved=True, reviewer="principal_eng"),
        expires_at=utc_now() - timedelta(minutes=1),
    )
    with pytest.raises(PatchApprovalError, match="expired"):
        agent.apply_patch(proposal.proposal_id)

    # Hash mismatch is blocked
    agent.record_patch_approval(
        proposal.proposal_id,
        ApprovalDecision(approved=True, reviewer="principal_eng", decision_notes="LGTM"),
        expires_at=utc_now() + timedelta(hours=4),
    )
    with pytest.raises(PatchApprovalError, match="Expected proposal_hash"):
        agent.apply_patch(proposal.proposal_id, expected_hash="0" * 64)

    # Exact matching approved hash applies cleanly and makes tests pass
    applied = agent.apply_patch(proposal.proposal_id, expected_hash=proposal.proposal_hash)
    assert applied.status == "APPLIED"
    after = agent.run_tests(["tests/test_math_ops.py"])
    assert after.passed is True
