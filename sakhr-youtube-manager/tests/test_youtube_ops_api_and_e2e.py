"""Milestone 3 FastAPI YouTube routes & end-to-end YouTubeManagerAgent integration test."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agents.analytics import AnalyticsAgent
from agents.growth_strategist import GrowthStrategistAgent
from agents.publishing import PublishingAgent
from agents.youtube_manager import YouTubeManagerAgent
from api.app import create_app
from core.config import ManagerSettings
from core.contracts import ApprovalDecision, TargetFormat
from core.llm import MockLLMProvider
from core.security import TokenVault
from intelligence.pipeline import IntelligencePipeline
from memory.repository import ManagerRepository
from production_client.client import AsyncProductionClient
from youtube_api.client import SandboxYouTubeClient
from youtube_api.oauth import YouTubeOAuthManager
from youtube_api.quotas import QuotaTracker


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_studio_m3_server(tmp_path: Path):
    """Launch sakhr-sci-fi-studio on localhost for full end-to-end Milestone 3 verification."""
    studio_root = Path(__file__).resolve().parents[2] / "sakhr-sci-fi-studio"
    port = _free_port()
    env = os.environ.copy()
    env["STUDIO_STORAGE_DIR"] = str(tmp_path / "studio_m3_storage")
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
            f"Studio M3 server failed to start.\nSTDOUT: {stdout.decode()}\nSTDERR: {stderr.decode()}"
        )

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_youtube_api_routes_end_to_end(tmp_path: Path) -> None:
    cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_api_storage",
        token_vault_key=TokenVault.generate_key(),
    )
    app = create_app(settings=cfg)
    client = TestClient(app)

    # 1. OAuth connect start + callback
    start_resp = client.post(
        "/api/v1/youtube/channels/connect/start",
        json={"channel_hint": "sakhr_main"},
    )
    assert start_resp.status_code == 200
    state = start_resp.json()["state"]

    cb_resp = client.post(
        "/api/v1/youtube/channels/connect/callback",
        json={
            "code": "oauth-code-abc",
            "state": state,
            "channel_id": "UC_API_01",
            "channel_title": "SAKHR Main",
            "handle": "@sakhrmain",
        },
    )
    assert cb_resp.status_code == 201

    # 2. Generate strategy
    strat_resp = client.post(
        "/api/v1/strategy/generate",
        json={"seed_domain": "hard sci-fi moon base", "target_duration_seconds": 30},
    )
    assert strat_resp.status_code == 201
    strategy_id = strat_resp.json()["strategy"]["strategy_id"]

    # 3. Prepare publish (paused at approval)
    prep_resp = client.post(
        "/api/v1/youtube/publish/prepare",
        json={
            "channel_id": "UC_API_01",
            "strategy_id": strategy_id,
            "bundle_id": "bundle_api_01",
            "desired_privacy": "private",
            "schedule_publish": True,
        },
    )
    assert prep_resp.status_code == 201
    record_id = prep_resp.json()["publishing_record"]["id"]

    video_file = tmp_path / "api_video.mp4"
    video_file.write_bytes(b"mock-mp4-data" * 50)

    # Blocked without approval -> 403
    blocked = client.post(
        f"/api/v1/youtube/publish/{record_id}/execute",
        json={"video_path": str(video_file)},
    )
    assert blocked.status_code == 403

    # Approved execution -> 200
    exec_resp = client.post(
        f"/api/v1/youtube/publish/{record_id}/execute",
        json={
            "video_path": str(video_file),
            "decision": {"approved": True, "reviewer": "channel_director", "decision_notes": "Go"},
        },
    )
    assert exec_resp.status_code == 200
    vid = exec_resp.json()["youtube_video_id"]
    assert vid.startswith("sbx_")

    # 4. Ingest analytics + run learning + inspect overview & quotas
    ingest_resp = client.post(
        "/api/v1/youtube/analytics/ingest",
        json={"channel_id": "UC_API_01", "youtube_video_id": vid, "snapshot_date": "2026-12-10"},
    )
    assert ingest_resp.status_code == 201

    learn_resp = client.post(
        "/api/v1/youtube/learning/analyze",
        json={"channel_id": "UC_API_01", "cycle_label": "cycle_01"},
    )
    assert learn_resp.status_code == 201
    assert learn_resp.json()["findings"]["sample_size"] == 1

    quotas_resp = client.get("/api/v1/youtube/quotas")
    assert quotas_resp.status_code == 200
    assert any(q["bucket_name"] == "videos.insert" and q["units_used"] == 1600 for q in quotas_resp.json())

    overview_resp = client.get("/api/v1/youtube/channels/UC_API_01/overview")
    assert overview_resp.status_code == 200
    assert len(overview_resp.json()["publishing_records"]) == 1
    assert overview_resp.json()["latest_recommendation"] is not None


async def test_e2e_youtube_manager_agent_full_cycle(
    live_studio_m3_server: str,
    tmp_path: Path,
) -> None:
    repo = ManagerRepository(tmp_path / "e2e_manager_storage")
    vault = TokenVault(TokenVault.generate_key())
    oauth = YouTubeOAuthManager(repository=repo, vault=vault, live_mode=False)
    _url, state = oauth.generate_authorization_url(channel_hint="e2e")
    await oauth.handle_callback(
        code="e2e-code-01",
        state=state,
        channel_id="UC_E2E_01",
        channel_title="SAKHR E2E Sci-Fi",
        handle="@sakhre2e",
    )

    quota_tracker = QuotaTracker(repository=repo)
    yt_client = SandboxYouTubeClient(repository=repo, quota_tracker=quota_tracker)
    intel = IntelligencePipeline(llm=MockLLMProvider(), repository=repo)
    prod_client = AsyncProductionClient(base_url=live_studio_m3_server, timeout=60.0)
    publishing = PublishingAgent(repository=repo, youtube_client=yt_client)
    analytics = AnalyticsAgent(repository=repo, youtube_client=yt_client)
    growth = GrowthStrategistAgent(repository=repo)

    manager = YouTubeManagerAgent(
        repository=repo,
        intelligence_pipeline=intel,
        production_client=prod_client,
        publishing_agent=publishing,
        analytics_agent=analytics,
        growth_strategist=growth,
    )

    prepared = await manager.prepare_channel_release(
        channel_id="UC_E2E_01",
        seed_domain="hard sci-fi orbital relay mysteries",
        dispatch_reviewer="human_producer",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=18,
        desired_privacy="private",
        schedule_publish=True,
    )
    assert prepared.bundle_status.qa_passed is True
    assert prepared.publishing_record.status == "AWAITING_APPROVAL"
    assert prepared.publishing_record.scheduled_publish_at is not None

    completed = await manager.finalize_and_learn(
        prepared=prepared,
        publish_decision=ApprovalDecision(
            approved=True,
            reviewer="channel_owner",
            decision_notes="Verified MP4, SRT, and schedule slot",
        ),
        snapshot_date="2026-12-10",
        cycle_label="e2e_cycle_1",
    )
    assert completed.publishing_record.status == "SCHEDULED"
    assert completed.upload_result.youtube_video_id.startswith("sbx_")
    assert completed.analytics_snapshot.views > 0
    assert completed.recommendation.findings["sample_size"] == 1
    assert repo.get_latest_recommendation("UC_E2E_01") is not None
