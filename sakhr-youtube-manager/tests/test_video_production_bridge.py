"""Milestone 2 cross-project integration test: YouTube Manager -> Studio video bundle -> Sandbox."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from agents.video_production import VideoProductionAgent
from core.contracts import ApprovalDecision, JobState
from core.llm import MockLLMProvider
from intelligence.pipeline import IntelligencePipeline
from memory.repository import ManagerRepository
from production_client.client import AsyncProductionClient
from youtube_api.sandbox_adapter import YouTubeSandboxAdapter


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_studio_m2_server(tmp_path: Path):
    """Launch sakhr-sci-fi-studio on a localhost port with isolated SQLite storage."""
    studio_root = Path(__file__).resolve().parents[2] / "sakhr-sci-fi-studio"
    port = _free_port()
    env = os.environ.copy()
    env["STUDIO_STORAGE_DIR"] = str(tmp_path / "studio_m2_storage")
    env["STUDIO_LLM_PROVIDER"] = "mock"
    env["STUDIO_RETRY_BASE_DELAY_SECONDS"] = "0.01"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "api.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(studio_root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            resp = httpx.get(f"{base_url}/health", timeout=0.5)
            if resp.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.1)

    if not ready:
        proc.terminate()
        stdout, stderr = proc.communicate(timeout=5)
        raise RuntimeError(
            f"Studio M2 server failed to start.\nSTDOUT: {stdout.decode()}\nSTDERR: {stderr.decode()}"
        )

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


async def test_manager_requests_video_bundle_and_holds_in_sandbox_approval(
    live_studio_m2_server: str,
    tmp_path: Path,
) -> None:
    repo = ManagerRepository(tmp_path / "manager_m2_storage")
    assert repo.get_schema_version() == 3

    intel = IntelligencePipeline(llm=MockLLMProvider(), repository=repo)
    pkg = await intel.generate_strategy_package(
        "hard sci-fi orbital signal thriller",
        target_duration_seconds=18,
    )
    approved_dispatch = intel.record_approval_decision(
        pkg.approval_gate.approval_id,
        ApprovalDecision(approved=True, reviewer="channel_producer", decision_notes="Produce bundle"),
    )

    client = AsyncProductionClient(base_url=live_studio_m2_server, timeout=60.0)
    sandbox = YouTubeSandboxAdapter(live_publish_enabled=False)
    prod_agent = VideoProductionAgent(client=client, sandbox_adapter=sandbox, repository=repo)

    result = await prod_agent.produce_and_stage(
        strategy=pkg.strategy,
        approval=approved_dispatch,
        require_studio_approval=True,
        commercial_required=True,
    )

    bundle = result.bundle_status
    assert bundle.state == JobState.AWAITING_APPROVAL
    assert bundle.qa_passed is True
    assert bundle.shot_progress.total_shots == 6
    assert bundle.shot_progress.completed_shots == 6
    assert bundle.video_asset is not None and Path(bundle.video_asset.file_path).exists()
    assert bundle.subtitle_asset is not None and Path(bundle.subtitle_asset.file_path).exists()
    assert bundle.thumbnail_asset is not None and Path(bundle.thumbnail_asset.file_path).exists()

    # Verify YouTubeSandboxAdapter holds artifacts in AWAITING_APPROVAL and never publishes live
    assert result.staged_sandbox["published"] is False
    assert result.staged_sandbox["state"] == "AWAITING_APPROVAL"
    assert repo.get_dispatch_by_job_id(bundle.bundle_job_id) is not None

    # Final human approval on studio transitions bundle to COMPLETED
    released = await client.approve_bundle(
        bundle.bundle_job_id,
        ApprovalDecision(approved=True, reviewer="studio_qa_lead", decision_notes="QA verified"),
    )
    assert released.state == JobState.COMPLETED
