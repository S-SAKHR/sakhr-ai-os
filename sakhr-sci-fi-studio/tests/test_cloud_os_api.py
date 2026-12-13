"""Tests for Phase 2 Cloud OS backend upgrades in sakhr-sci-fi-studio."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from api.app import create_app
from core.config import StudioSettings


def test_cors_auth_and_system_capabilities(tmp_path: Path) -> None:
    secured_cfg = StudioSettings(
        storage_dir=tmp_path / "secured_storage",
        llm_provider="mock",
        require_auth=True,
        jwt_secret="super-secret-sakhr-jwt-key-1234",
    )
    app = create_app(settings=secured_cfg)
    client = TestClient(app)

    # Capabilities & health remain publicly inspectable
    caps_resp = client.get("/api/v1/system/capabilities")
    assert caps_resp.status_code == 200
    caps = caps_resp.json()
    by_id = {c["id"]: c["status"] for c in caps["capabilities"]}
    assert by_id["llm_narrative"] == "CREDENTIALS_REQUIRED"
    assert by_id["object_storage"] == "CREDENTIALS_REQUIRED"
    assert by_id["gpu_video_diffusion"] == "EXTERNAL_GPU_REQUIRED"
    assert by_id["research_discovery"] == "LIVE"

    # Protected routes reject missing token when require_auth=True
    unauth = client.get("/api/v1/models")
    assert unauth.status_code == 401

    # Invalid token rejected
    bad_tok = client.get("/api/v1/models", headers={"Authorization": "Bearer not.a.jwt"})
    assert bad_tok.status_code == 401

    # Bootstrap issues real HS256 JWT in dev mode
    boot = client.post("/api/v1/auth/bootstrap", json={"operator_id": "director_01", "role": "admin"})
    assert boot.status_code == 200
    token = boot.json()["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["operator_id"] == "director_01"
    assert me.json()["auth_mode"] == "jwt"

    authed_models = client.get(
        "/api/v1/models",
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "http://localhost:3000",
        },
    )
    assert authed_models.status_code == 200
    assert authed_models.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_media_library_and_design_profile_persistence(studio_settings: StudioSettings) -> None:
    app = create_app(settings=studio_settings)
    client = TestClient(app)

    # Default design profile
    dp = client.get("/api/v1/design/profile")
    assert dp.status_code == 200
    assert dp.json()["theme_mode"] == "command-midnight"

    # Update design profile & verify durability across fresh app instance
    updated_dp = client.put(
        "/api/v1/design/profile",
        json={
            "profile_id": "default",
            "name": "Orbital Cobalt",
            "theme_mode": "youtube-cobalt",
            "tokens": {
                "bg_canvas": "#060913",
                "bg_surface": "#0b1222",
                "bg_elevated": "#141e36",
                "accent_primary": "#60a5fa",
                "accent_secondary": "#a78bfa",
                "accent_emerald": "#10b981",
                "accent_amber": "#f59e0b",
                "accent_magenta": "#ec4899",
                "text_primary": "#f8fafc",
                "text_muted": "#94a3b8",
                "border_radius_px": 14,
                "glow_intensity": 0.8,
                "surface_opacity": 0.9,
                "density": "compact",
                "font_scale": 1.05,
            },
        },
    )
    assert updated_dp.status_code == 200
    assert updated_dp.json()["name"] == "Orbital Cobalt"

    reopened_client = TestClient(create_app(settings=studio_settings))
    assert reopened_client.get("/api/v1/design/profile").json()["theme_mode"] == "youtube-cobalt"

    # Media Library create + upload + search + preview + content + delete
    created = client.post(
        "/api/v1/library/items",
        json={
            "title": "Orbital Script Notes",
            "folder": "scripts",
            "tags": ["kepler", "v1"],
            "media_type": "document",
            "mime_type": "text/plain",
            "inline_text": "INT. RELAY DECK - NIGHT\nTelemetry pulse detected.",
        },
    )
    assert created.status_code == 201
    med_id = created.json()["asset_id"]
    assert created.json()["storage_provider"] == "local"

    uploaded = client.post(
        "/api/v1/library/upload",
        data={"title": "Key Art Plate", "folder": "renders", "tags": "poster,sci-fi"},
        files={"file": ("plate.png", b"\x89PNG\r\n\x1a\nfakepng", "image/png")},
    )
    assert uploaded.status_code == 201
    up_id = uploaded.json()["asset_id"]
    assert uploaded.json()["media_type"] == "image"

    search = client.get("/api/v1/library/items", params={"q": "Orbital", "folder": "scripts", "tag": "kepler"})
    assert search.status_code == 200
    assert len(search.json()) == 1
    assert search.json()[0]["asset_id"] == med_id

    folders = client.get("/api/v1/library/folders")
    assert folders.status_code == 200
    assert {f["folder"]: f["item_count"] for f in folders.json()} == {"renders": 1, "scripts": 1}

    preview = client.get(f"/api/v1/library/items/{med_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["cloud_status"] == "CREDENTIALS_REQUIRED"
    assert preview.json()["preview_url"] == f"/api/v1/library/items/{med_id}/content"

    streamed = client.get(preview.json()["preview_url"])
    assert streamed.status_code == 200
    assert "Telemetry pulse detected" in streamed.text

    patched = client.patch(f"/api/v1/library/items/{up_id}", json={"tags": ["poster", "approved"]})
    assert patched.status_code == 200
    assert "approved" in patched.json()["tags"]

    deleted = client.delete(f"/api/v1/library/items/{med_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/library/items/{med_id}").status_code == 404


def test_research_discovery_and_workflow_sse(studio_settings: StudioSettings) -> None:
    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2612.0001</id>
        <published>2026-12-01T00:00:00Z</published>
        <title>Laser Ablation for Orbital Debris</title>
        <summary>Study of pulsed laser momentum transfer in LEO.</summary>
        <author><name>Dr. Elena Vance</name></author>
        <category term="astro-ph.IM" />
      </entry>
    </feed>"""

    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Space Feed</title>
      <item>
        <title>New Deep Space Relay Test</title>
        <link>https://example.org/news/relay</link>
        <description>Optical downlink reaches 400 Mbps from lunar orbit.</description>
      </item>
    </channel></rss>"""

    def mock_transport(request: httpx.Request) -> httpx.Response:
        if "arxiv.org" in request.url.host:
            return httpx.Response(200, text=arxiv_xml)
        if "example.org" in request.url.host:
            return httpx.Response(200, text=rss_xml)
        return httpx.Response(503, text="unavailable")

    app = create_app(settings=studio_settings)
    app.state.research_http_transport = httpx.MockTransport(mock_transport)
    client = TestClient(app)

    # SSRF block on local RSS URL
    ssrf = client.post("/api/v1/research/discover/rss", json={"feed_url": "http://127.0.0.1:8001/rss"})
    assert ssrf.status_code == 400

    arx = client.post("/api/v1/research/discover/arxiv", json={"query": "orbital debris", "max_results": 3})
    assert arx.status_code == 200
    assert arx.json()["fetch_status"] == "live"
    assert arx.json()["fetched_count"] == 1
    assert arx.json()["items"][0]["authors"] == ["Dr. Elena Vance"]

    rss = client.post("/api/v1/research/discover/rss", json={"feed_url": "https://example.org/feed.xml"})
    assert rss.status_code == 200
    assert rss.json()["fetched_count"] == 1

    # Failing upstream reports honest upstream_unavailable
    fail_rss = client.post("/api/v1/research/discover/rss", json={"feed_url": "https://down.invalid/feed.xml"})
    assert fail_rss.status_code == 200
    assert fail_rss.json()["fetch_status"] == "upstream_unavailable"
    assert fail_rss.json()["fetched_count"] == 0

    stored_research = client.get("/api/v1/research/items")
    assert stored_research.status_code == 200
    assert len(stored_research.json()) == 2

    # Workflow CRUD + execution + SSE event stream
    templates = client.get("/api/v1/workflows/templates")
    assert templates.status_code == 200
    tpl = templates.json()[0]

    created_wf = client.post(
        "/api/v1/workflows",
        json={
            "name": tpl["name"],
            "description": tpl["description"],
            "nodes": tpl["nodes"],
            "edges": tpl["edges"],
        },
    )
    assert created_wf.status_code == 201
    wf_id = created_wf.json()["workflow_id"]

    run_resp = client.post(f"/api/v1/workflows/{wf_id}/runs", json={"trigger_source": "test_runner"})
    assert run_resp.status_code == 201
    run_data = run_resp.json()
    assert run_data["status"] == "BLOCKED_REQUIREMENTS"
    assert [e["capability_status"] for e in run_data["events"]] == [
        "LIVE",
        "LIVE",
        "EXTERNAL_GPU_REQUIRED",
    ]
    run_id = run_data["run_id"]

    sse_resp = client.get(f"/api/v1/workflows/runs/{run_id}/events")
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers["content-type"]
    assert "event: step" in sse_resp.text
    assert "event: done" in sse_resp.text
