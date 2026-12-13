"""Cross-service HTTP contract integration test between manager and studio."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from core.contracts import ApprovalDecision, JobState
from core.llm import MockLLMProvider
from intelligence.pipeline import IntelligencePipeline
from memory.repository import ManagerRepository
from production_client.client import AsyncProductionClient


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_studio_server(tmp_path: Path):
    """Launch sakhr-sci-fi-studio in an isolated subprocess on a free localhost port."""
    studio_root = Path(__file__).resolve().parents[2] / "sakhr-sci-fi-studio"
    port = _free_port()
    env = os.environ.copy()
    env["STUDIO_STORAGE_DIR"] = str(tmp_path / "studio_storage")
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
            f"Studio server failed to start.\nSTDOUT: {stdout.decode()}\nSTDERR: {stderr.decode()}"
        )

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


async def test_end_to_end_manager_to_studio_contract_flow(
    live_studio_server: str,
    tmp_path: Path,
) -> None:
    repo = ManagerRepository(tmp_path / "manager_storage")
    pipeline = IntelligencePipeline(llm=MockLLMProvider(), repository=repo)
    pkg = await pipeline.generate_strategy_package("deep space anomaly documentaries")

    approved_gate = pipeline.record_approval_decision(
        pkg.approval_gate.approval_id,
        ApprovalDecision(approved=True, reviewer="channel_producer", decision_notes="Approved"),
    )

    client = AsyncProductionClient(base_url=live_studio_server)
    health = await client.health()
    assert health["status"] == "ok"

    # Submit to studio (studio pauses at its own approval gate)
    studio_job = await client.submit_strategy(pkg.strategy, approval=approved_gate)
    assert studio_job.state == JobState.AWAITING_APPROVAL

    # Idempotent re-submit returns same studio job_id
    studio_job_retry = await client.submit_strategy(pkg.strategy, approval=approved_gate)
    assert studio_job_retry.job_id == studio_job.job_id

    # Approve on studio -> studio executes 4 creative agents -> COMPLETED
    completed = await client.approve_job(
        studio_job.job_id,
        ApprovalDecision(approved=True, reviewer="studio_lead", decision_notes="Run blueprint"),
    )
    assert completed.state == JobState.COMPLETED
    assert completed.project_id is not None

    # Fetch persisted SceneDatabase across HTTP contract
    scene_db = await client.get_scene_database(completed.project_id)
    assert scene_db["manifest"]["project_id"] == completed.project_id
    assert len(scene_db["scenes"]) == 3
    assert all(len(scene["shots"]) >= 2 for scene in scene_db["scenes"])
