"""Slice 3 & interactive console tests: Studio Console HTML, asset containment, GPU packet, Eng Agent."""

from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from core.config import StudioSettings
from core.contracts import ApprovalDecision, AssetRecord
from memory.repository import compute_sha256


def test_studio_console_renders_and_resolves_approval_queue(studio_settings: StudioSettings) -> None:
    app = create_app(settings=studio_settings)
    client = TestClient(app)

    html = client.get("/console")
    assert html.status_code == 200
    assert "SAKHR Sci-Fi Studio Console" in html.text

    js = client.get("/console/static/app.js")
    assert js.status_code == 200
    assert "renderApprovals" in js.text

    # Create a job paused at AWAITING_APPROVAL
    job_resp = client.post(
        "/api/v1/jobs",
        json={
            "idempotency_key": "console-job-0001",
            "project_title": "Console Orbit",
            "prompt": "A lunar observatory intercepts a rhythmic gravity-wave pulse.",
            "require_human_approval": True,
        },
    )
    assert job_resp.status_code == 202
    job_id = job_resp.json()["job_id"]

    summary = client.get("/api/v1/console/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert len(data["models"]) >= 1
    assert any(item["target_id"] == job_id for item in data["approval_queue"])

    approve_url = next(
        item["approve_url"] for item in data["approval_queue"] if item["target_id"] == job_id
    )
    approved = client.post(
        approve_url,
        json={"approved": True, "reviewer": "console_operator", "decision_notes": "Ship"},
    )
    assert approved.status_code == 200
    assert approved.json()["state"] == "COMPLETED"

    summary_after = client.get("/api/v1/console/summary").json()
    assert not any(item["target_id"] == job_id for item in summary_after["approval_queue"])
    assert len(summary_after["projects"]) == 1


def test_studio_console_interactive_routes_and_asset_containment(
    studio_settings: StudioSettings,
    tmp_path: Path,
) -> None:
    app = create_app(settings=studio_settings)
    client = TestClient(app)

    # Root redirect & favicon
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307)
    assert root.headers["location"] == "/console"
    assert client.get("/favicon.ico").status_code == 204

    html = client.get("/console")
    assert html.status_code == 200
    assert "Create Movie &amp; Run Pipeline" in html.text
    assert "Sandboxed Eng Agent" in html.text
    assert "toastContainer" in html.text

    # Produce full video bundle -> staged in QA Approval Queue + media assets created
    bundle_resp = client.post(
        "/api/v1/production/bundles",
        json={
            "idempotency_key": "console-bundle-0001",
            "project_title": "Europa Signal",
            "prompt": "An ice-penetrating probe on Europa receives a structured harmonic echo.",
            "target_duration_seconds": 18,
            "commercial_required": True,
            "require_human_approval": True,
        },
    )
    assert bundle_resp.status_code == 202
    bundle_data = bundle_resp.json()
    bundle_id = bundle_data["bundle_job_id"]
    video_asset_id = bundle_data["video_asset"]["asset_id"]
    srt_asset_id = bundle_data["subtitle_asset"]["asset_id"]
    thumb_asset_id = bundle_data["thumbnail_asset"]["asset_id"]

    # Stream MP4, SRT, and PNG safely from assets_dir
    vid_res = client.get(f"/api/v1/assets/{video_asset_id}/content")
    assert vid_res.status_code == 200
    assert vid_res.headers["content-type"].startswith("video/mp4")
    assert len(vid_res.content) > 0

    srt_res = client.get(f"/api/v1/assets/{srt_asset_id}/content")
    assert srt_res.status_code == 200
    assert "-->" in srt_res.text

    thumb_res = client.get(f"/api/v1/assets/{thumb_asset_id}/content")
    assert thumb_res.status_code == 200
    assert thumb_res.headers["content-type"].startswith("image/png")

    # Path traversal & containment checks on /api/v1/assets/{asset_id}/content
    repo = app.state.repository
    outside_file = tmp_path / "secret_outside.mp4"
    outside_file.write_bytes(b"secret-outside-bytes")
    outside_asset = repo.register_asset(
        AssetRecord(
            project_id=bundle_data["project_id"],
            asset_type="final_video",
            file_path=str(outside_file),
            sha256_hash=compute_sha256(outside_file),
            license_tag="Internal-MIT-Compatible",
        )
    )
    assert client.get(f"/api/v1/assets/{outside_asset.asset_id}/content").status_code == 403

    traversal_asset = repo.register_asset(
        AssetRecord(
            project_id=bundle_data["project_id"],
            asset_type="final_video",
            file_path="../../etc/passwd",
            sha256_hash="0" * 64,
            license_tag="Internal-MIT-Compatible",
        )
    )
    assert client.get(f"/api/v1/assets/{traversal_asset.asset_id}/content").status_code == 403

    disallowed_ext_file = repo.assets_dir / "leak.db"
    disallowed_ext_file.parent.mkdir(parents=True, exist_ok=True)
    disallowed_ext_file.write_bytes(b"sqlite-db")
    disallowed_asset = repo.register_asset(
        AssetRecord(
            project_id=bundle_data["project_id"],
            asset_type="shot_clip",
            file_path=str(disallowed_ext_file),
            sha256_hash=compute_sha256(disallowed_ext_file),
            license_tag="Internal-MIT-Compatible",
        )
    )
    assert client.get(f"/api/v1/assets/{disallowed_asset.asset_id}/content").status_code == 403
    assert client.get("/api/v1/assets/asset_does_not_exist/content").status_code == 404

    # Export GPU Worker Packet
    pkt_res = client.post(f"/api/v1/production/bundles/{bundle_id}/worker-packet")
    assert pkt_res.status_code == 200
    assert pkt_res.json()["packet"]["project_id"] == bundle_data["project_id"]
    assert len(pkt_res.json()["packet"]["tasks"]) >= 1

    # Console summary includes project research, continuity_refs, and bundle
    summary = client.get("/api/v1/console/summary")
    assert summary.status_code == 200
    s_data = summary.json()
    assert len(s_data["projects"]) == 1
    assert "research" in s_data["projects"][0]
    assert len(s_data["projects"][0]["continuity_refs"]["character_bibles"]) >= 1

    # Sandboxed Eng Agent inspection & patch proposal listing
    files_res = client.get("/api/v1/console/eng/files?rel_dir=api")
    assert files_res.status_code == 200
    assert any("api/app.py" in f for f in files_res.json()["files"])
    assert client.get("/api/v1/console/eng/file?path=.env").status_code == 403
    assert client.get("/api/v1/console/eng/file?path=../outside.txt").status_code == 403
    ok_read = client.get("/api/v1/console/eng/file?path=api/routes_health.py")
    assert ok_read.status_code == 200
    assert "health" in ok_read.json()["content"].lower()

    proposal, _ = app.state.eng_agent.propose_patch(
        target_path="api/routes_health.py",
        new_content=ok_read.json()["content"],
        rationale="No-op audit check from console test",
    )
    proposals_res = client.get("/api/v1/console/eng/proposals")
    assert proposals_res.status_code == 200
    assert any(p["proposal_id"] == proposal.proposal_id for p in proposals_res.json())

    decide_res = client.post(
        f"/api/v1/console/eng/proposals/{proposal.proposal_id}/decide",
        json=ApprovalDecision(approved=True, reviewer="eng_reviewer", decision_notes="Audited").model_dump(),
    )
    assert decide_res.status_code == 200
    assert decide_res.json()["status"] == "APPROVED"
