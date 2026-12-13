"""Slice 3 & interactive console tests: strict multi-channel isolation and YouTube Operator Console."""

from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from api.app import create_app
from core.config import ManagerSettings
from core.security import TokenVault
from production_client.client import AsyncProductionClient


def _connect_channel(client: TestClient, cid: str, title: str, handle: str) -> None:
    start = client.post("/api/v1/youtube/channels/connect/start", json={"channel_hint": cid})
    assert start.status_code == 200
    state = start.json()["state"]
    cb = client.post(
        "/api/v1/youtube/channels/connect/callback",
        json={
            "code": f"code-{cid}",
            "state": state,
            "channel_id": cid,
            "channel_title": title,
            "handle": handle,
        },
    )
    assert cb.status_code == 201


def test_multichannel_isolation_and_console_workflow(tmp_path: Path) -> None:
    cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_multi_storage",
        token_vault_key=TokenVault.generate_key(),
    )
    app = create_app(settings=cfg)
    client = TestClient(app)

    # Console renders HTML & JS cleanly
    html = client.get("/console")
    assert html.status_code == 200
    assert "SAKHR YouTube Manager Console" in html.text
    assert client.get("/console/static/app.js").status_code == 200

    _connect_channel(client, "UC_ALPHA", "Alpha Sci-Fi", "@alpha")
    _connect_channel(client, "UC_BETA", "Beta Sci-Fi", "@beta")

    # Generate two separate strategies & prepare separate channel publishing records
    strat_a = client.post(
        "/api/v1/strategy/generate",
        json={"seed_domain": "alpha orbital mystery", "target_duration_seconds": 30},
    ).json()["strategy"]["strategy_id"]
    strat_b = client.post(
        "/api/v1/strategy/generate",
        json={"seed_domain": "beta deep space ai", "target_duration_seconds": 30},
    ).json()["strategy"]["strategy_id"]

    prep_a = client.post(
        "/api/v1/youtube/publish/prepare",
        json={"channel_id": "UC_ALPHA", "strategy_id": strat_a, "bundle_id": "b_alpha", "schedule_publish": True},
    ).json()
    prep_b = client.post(
        "/api/v1/youtube/publish/prepare",
        json={"channel_id": "UC_BETA", "strategy_id": strat_b, "bundle_id": "b_beta", "schedule_publish": True},
    ).json()

    rec_a = prep_a["publishing_record"]["id"]
    appr_a = prep_a["approval_request"]["approval_id"]
    rec_b = prep_b["publishing_record"]["id"]
    appr_b = prep_b["approval_request"]["approval_id"]

    # Cross-channel isolation checks: Alpha CANNOT read, approve, or execute Beta's resources
    assert client.get(f"/api/v1/youtube/channels/UC_ALPHA/records/{rec_b}").status_code == 403
    assert (
        client.post(
            f"/api/v1/console/channels/UC_ALPHA/approvals/{appr_b}",
            json={"approved": True, "reviewer": "alpha_op"},
        ).status_code
        == 403
    )

    video_file = tmp_path / "sample.mp4"
    video_file.write_bytes(b"mp4-sample-bytes" * 40)
    assert (
        client.post(
            f"/api/v1/youtube/channels/UC_ALPHA/publish/{rec_b}/execute",
            json={"video_path": str(video_file)},
        ).status_code
        == 403
    )

    # Approve and execute Alpha's release via channel-scoped Console endpoint
    ok_appr = client.post(
        f"/api/v1/console/channels/UC_ALPHA/approvals/{appr_a}",
        json={"approved": True, "reviewer": "alpha_op", "decision_notes": "Verified"},
    )
    assert ok_appr.status_code == 200
    exec_a = client.post(
        f"/api/v1/youtube/channels/UC_ALPHA/publish/{rec_a}/execute",
        json={"video_path": str(video_file)},
    )
    assert exec_a.status_code == 200
    vid_a = exec_a.json()["youtube_video_id"]

    # Ingest analytics & run learning ONLY for Alpha
    assert (
        client.post(
            "/api/v1/youtube/analytics/ingest",
            json={"channel_id": "UC_ALPHA", "youtube_video_id": vid_a, "snapshot_date": "2026-12-11"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/youtube/learning/analyze",
            json={"channel_id": "UC_ALPHA", "cycle_label": "alpha_w1"},
        ).status_code
        == 201
    )

    # Verify Console overview strict isolation
    alpha_view = client.get("/api/v1/console/overview?channel_id=UC_ALPHA").json()
    beta_view = client.get("/api/v1/console/overview?channel_id=UC_BETA").json()

    assert [r["id"] for r in alpha_view["publishing_records"]] == [rec_a]
    assert [r["id"] for r in beta_view["publishing_records"]] == [rec_b]
    assert len(alpha_view["analytics_snapshots"]) == 1
    assert len(beta_view["analytics_snapshots"]) == 0
    assert len(alpha_view["recommendations"]) == 1
    assert len(beta_view["recommendations"]) == 0

    alpha_insert_quota = next(q for q in alpha_view["quotas"] if q["bucket_name"] == "videos.insert")
    beta_insert_quota = next(q for q in beta_view["quotas"] if q["bucket_name"] == "videos.insert")
    assert alpha_insert_quota["units_used"] == 1600
    assert beta_insert_quota["units_used"] == 0


def test_youtube_console_interactive_produce_stage_and_sandbox_publish(tmp_path: Path) -> None:
    sample_mp4 = tmp_path / "studio_bundle_final.mp4"
    sample_mp4.write_bytes(b"ftypmp42-interactive-test-video" * 50)
    sample_srt = tmp_path / "subtitles.srt"
    sample_srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nTelemetry online.\n", encoding="utf-8")
    sample_png = tmp_path / "thumbnail.png"
    sample_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    now = datetime.now(timezone.utc).isoformat()
    bundle_payload = {
        "schema_version": "1.0.0",
        "bundle_job_id": "bundle_console_01",
        "idempotency_key": "ym-bundle-console-01",
        "project_id": "proj_console_01",
        "state": "COMPLETED",
        "current_stage": "completed",
        "shot_progress": {"total_shots": 2, "completed_shots": 2, "failed_shots": 0, "strategy_breakdown": {}},
        "qa_passed": True,
        "qa_report": {"passed": True},
        "video_asset": {
            "asset_id": "asset_vid_01",
            "asset_type": "final_video",
            "file_path": str(sample_mp4),
            "sha256_hash": "a" * 64,
            "duration_seconds": 18.0,
            "license_tag": "Internal-MIT-Compatible",
        },
        "subtitle_asset": {
            "asset_id": "asset_srt_01",
            "asset_type": "subtitle_srt",
            "file_path": str(sample_srt),
            "sha256_hash": "b" * 64,
            "duration_seconds": 18.0,
            "license_tag": "Internal-MIT-Compatible",
        },
        "thumbnail_asset": {
            "asset_id": "asset_png_01",
            "asset_type": "thumbnail_image",
            "file_path": str(sample_png),
            "sha256_hash": "c" * 64,
            "duration_seconds": None,
            "license_tag": "Internal-MIT-Compatible",
        },
        "scene_database_path": None,
        "pending_approval": None,
        "error_message": None,
        "created_at": now,
        "updated_at": now,
    }

    def studio_transport(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/production/bundles":
            return httpx.Response(202, json=bundle_payload)
        if request.method == "GET" and request.url.path == "/api/v1/production/bundles/bundle_console_01":
            return httpx.Response(200, json=bundle_payload)
        return httpx.Response(404, json={"detail": "Not found"})

    cfg = ManagerSettings(
        storage_dir=tmp_path / "ym_interactive_storage",
        token_vault_key=TokenVault.generate_key(),
    )
    prod_client = AsyncProductionClient(
        base_url="http://studio.local",
        transport=httpx.MockTransport(studio_transport),
    )
    app = create_app(settings=cfg, production_client=prod_client)
    client = TestClient(app)

    # Root redirect & favicon + interactive UI checks
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307)
    assert root.headers["location"] == "/console"
    assert client.get("/favicon.ico").status_code == 204
    html = client.get("/console")
    assert html.status_code == 200
    assert "Quick Channel Setup (Sandbox OAuth)" in html.text
    assert "Trend &amp; Strategy Lab" in html.text
    assert "toastContainer" in html.text

    # Connect sandbox channel via OAuth start/callback
    _connect_channel(client, "UC_INTERACTIVE", "Interactive Sci-Fi", "@interactive")

    # Discover trends & strategy
    strat_res = client.post(
        "/api/v1/strategy/generate",
        json={"seed_domain": "orbital anomaly telemetry", "target_duration_seconds": 24},
    )
    assert strat_res.status_code == 201
    strategy_id = strat_res.json()["strategy"]["strategy_id"]

    # Produce & Stage Video from strategy card
    stage_res = client.post(
        "/api/v1/console/channels/UC_INTERACTIVE/produce-and-stage",
        json={
            "strategy_id": strategy_id,
            "desired_privacy": "private",
            "schedule_publish": True,
            "commercial_required": True,
            "reviewer": "channel_operator",
        },
    )
    assert stage_res.status_code == 201
    record_id = stage_res.json()["publishing_record"]["id"]

    # Overview reflects trend_reports and staged pending approval with video_path
    ov = client.get("/api/v1/console/overview?channel_id=UC_INTERACTIVE").json()
    assert len(ov["trend_reports"]) >= 1
    pending = next(p for p in ov["pending_approvals"] if p["record_id"] == record_id)
    assert pending["video_path"] == str(sample_mp4)

    # Approve & Execute Sandbox Publish
    exec_res = client.post(
        f"/api/v1/console/channels/UC_INTERACTIVE/publish/{record_id}/approve-and-execute",
        json={"reviewer": "channel_operator", "decision_notes": "Ship sandbox"},
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["mode"] == "sandbox"
    yt_vid = exec_res.json()["youtube_video_id"]
    assert yt_vid.startswith("sbx_")

    # Ingest Sandbox Analytics & Run Learning Cycle
    assert (
        client.post(
            "/api/v1/youtube/analytics/ingest",
            json={"channel_id": "UC_INTERACTIVE", "youtube_video_id": yt_vid},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/youtube/learning/analyze",
            json={"channel_id": "UC_INTERACTIVE", "cycle_label": "interactive_cycle"},
        ).status_code
        == 201
    )

    ov_after = client.get("/api/v1/console/overview?channel_id=UC_INTERACTIVE").json()
    assert len(ov_after["pending_approvals"]) == 0
    assert len(ov_after["analytics_snapshots"]) == 1
    assert len(ov_after["recommendations"]) == 1
    assert ov_after["publishing_records"][0]["youtube_video_id"] == yt_vid
