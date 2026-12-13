# SAKHR AI Creative Operating System — Architecture & Cloud Audit

> **SAKHR AI Creative Operating System** (`SCI-FI STUDIO × AI MANAGEMENT × CREATIVE INTELLIGENCE`)  
> Cloud-first modular monorepo uniting autonomous sci-fi narrative & video production with intelligence-driven YouTube operations, visual workflow orchestration, and an adaptive token-driven Web OS.

---

## 1. Monorepo Inventory & Verified Baseline Capabilities

Baseline verification executed against existing test suites (zero modifications prior to audit):
- `sakhr-sci-fi-studio`: **26/26 tests passing** (`pytest -v`)
- `sakhr-youtube-manager`: **21/21 tests passing** (`pytest -v`)
- Root `backend/` directory contains empty/scaffold placeholders (`backend/main.py`, `backend/core/*`) superseded by the two active modular monolith services.

### 1.1 `sakhr-sci-fi-studio` (Verified Capabilities)
- **FastAPI Service (`api/app.py`)**:
  - `GET /health` — liveness probe
  - `GET /api/v1/models`, `GET /api/v1/models/{model_id}` — explicit model registry with license, VRAM, and quota metadata
  - `POST /api/v1/creative/blueprints`, `GET /api/v1/creative/projects/{project_id}/scene-db` — narrative blueprint & `SceneDatabase` generation/retrieval
  - `POST /api/v1/jobs`, `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/jobs/{job_id}/approve` — idempotent approval-gated production job orchestrator
  - `POST /api/v1/production/bundles`, `GET /api/v1/production/bundles/{bundle_job_id}`, `POST /api/v1/production/bundles/{bundle_job_id}/approve`, `POST /api/v1/production/bundles/{bundle_job_id}/worker-packet` — video + audio + SRT + thumbnail + QA bundle pipeline & GPU worker packet export
  - `GET /console`, `GET /api/v1/console/summary`, `GET /api/v1/assets/{asset_id}/content`, and sandboxed engineering console routes (`/api/v1/console/eng/*`)
- **Agents & Pipelines**:
  - `ResearchAgent`, `StoryArchitectAgent`, `ScreenplayWriterAgent`, `StoryboardAgent`, `CreativePipeline`
  - `VisualReferenceManager` (character/environment bibles & shot continuity anchors)
  - `LongformVideoEngine`, `AudioLabPipeline`, `PostProductionAssembler`, `QAReport` (CPU-safe deterministic plates + FFmpeg muxing)
  - `ModelRouter` & `GPUWorkerPacket` export/import for external GPU workers (`flux-1-schnell`, `wan-2.2`, `hunyuanvideo-1.5`, `ltx-2.5`, `framepack`, `xtts-v2`)
  - `SoftwareEngineeringAgent` + `SandboxGuard` (approval-gated code patch proposals; never auto-applies)
- **Persistence Layer (`memory/`)**:
  - `AbstractStudioRepository` implemented by both `StudioRepository` (SQLite, migrations v1–v2) and `PostgresStudioRepository` (PostgreSQL + `pgvector` HNSW cosine similarity, migration v1).
  - Tables: `projects`, `characters`, `environments`, `scenes`, `shots`, `assets`, `jobs`, `approvals`, `agent_runs`, `model_quota_usage`, `bundle_jobs`, `code_patch_proposals`.

### 1.2 `sakhr-youtube-manager` (Verified Capabilities)
- **FastAPI Service (`api/app.py`)**:
  - `GET /health` — liveness probe
  - `POST /api/v1/strategy/generate`, `POST /api/v1/strategy/approvals/{approval_id}` — trend intelligence + content strategy + approval gate
  - `POST /api/v1/production/dispatch`, `POST /api/v1/production/video-bundle`, `GET /api/v1/production/video-bundle/{bundle_job_id}` — HTTP bridge to `sakhr-sci-fi-studio` via `AsyncProductionClient` with `Idempotency-Key` and human approval checks
  - `POST /api/v1/youtube/channels/connect/start`, `POST /api/v1/youtube/channels/connect/callback`, `POST /api/v1/youtube/publish/prepare`, `POST /api/v1/youtube/publish/{record_id}/execute`, `GET /api/v1/youtube/channels/{channel_id}/records/{record_id}`, `POST /api/v1/youtube/channels/{channel_id}/publish/{record_id}/execute`, `POST /api/v1/youtube/analytics/ingest`, `POST /api/v1/youtube/learning/analyze`, `GET /api/v1/youtube/quotas`, `GET /api/v1/youtube/channels/{channel_id}/quotas`, `GET /api/v1/youtube/channels/{channel_id}/overview`
  - `GET /console`, `GET /api/v1/console/overview`, `POST /api/v1/console/channels/{channel_id}/approvals/{approval_id}`, `POST /api/v1/console/channels/{channel_id}/produce-and-stage`, `POST /api/v1/console/channels/{channel_id}/publish/{record_id}/approve-and-execute`
- **Security & Ops**:
  - `TokenVault` (Fernet AES-128-CBC + HMAC-SHA256) encrypting OAuth tokens at rest + regex log redaction (`redact_sensitive_text`, `redact_sensitive_fields`)
  - Strict channel isolation (`ChannelIsolationError`) across OAuth, publishing, analytics, and recommendations
  - `QuotaTracker` daily quota ledger enforcement
  - Safe default `SandboxYouTubeClient` unless both `YM_YOUTUBE_LIVE_MODE` and `YM_YOUTUBE_LIVE_PUBLISH_ENABLED` are explicitly true
- **Persistence Layer (`memory/`)**:
  - `AbstractManagerRepository` implemented by `ManagerRepository` (SQLite, migrations v1–v3) and `PostgresManagerRepository` (PostgreSQL + `pgvector`, migration v1).
  - Tables: `trend_reports`, `strategies`, `approvals`, `agent_runs`, `production_dispatches`, `channels`, `oauth_tokens`, `quota_ledger`, `publishing_records`, `analytics_snapshots`, `strategy_recommendations`.

---

## 2. Cloud Readiness Gaps & Phase 2–4 Upgrades

| Gap Area | Current Baseline State | Target Cloud OS Upgrade |
|---|---|---|
| **Browser Access (CORS)** | No CORS middleware configured | Configurable `CORS_ALLOWED_ORIGINS` supporting Vercel/Cloudflare Pages & local Next.js (`localhost:3000`) |
| **Operator Auth** | Trusted local operator string in request payloads | Unified JWT (`HS256`) / Bearer operator auth middleware + `/api/v1/auth/bootstrap` safe local dev token flow + optional enforcement via `SAKHR_REQUIRE_AUTH` |
| **Honest Capability Reporting** | Static model metadata only | `GET /api/v1/system/capabilities` on both services reporting real-time `LIVE \| CREDENTIALS_REQUIRED \| EXTERNAL_GPU_REQUIRED` per provider, DB, storage, and YouTube |
| **Object Storage & Media Library** | Local filesystem `storage/assets/` only | `CloudStorageService` (S3 / Cloudflare R2 via `boto3` + presigned URLs + local dev fallback) & `/api/v1/library/*` search, tags, folders, metadata, presigned preview |
| **Design System Persistence** | Hardcoded static CSS in `/console` | `DesignProfile` CRUD (`GET/PUT /api/v1/design/profile`) persisted in Studio DB |
| **Live Research Feeds** | Mock/LLM research only | `ResearchDiscovery` endpoints (`/api/v1/research/*`) fetching real public arXiv Atom & RSS feeds cleanly with offline/network-error resilience |
| **Visual Workflow Orchestrator** | Linear hardcoded job/bundle flows | `WorkflowDefinition` & `WorkflowRun` CRUD + SSE event streaming (`/api/v1/workflows/*`) |
| **Unified Frontend** | Separate vanilla HTML `/console` pages | Next.js App Router (`apps/web`) with unified token-driven Hybrid Design System, responsive navigation, `Cmd/Ctrl+K` command palette, and 8 dedicated OS workspaces |
| **Cloud Packaging** | Local scripts only | Production `Dockerfile`s, `infra/render.yaml`, `apps/web/vercel.json`, and `docs/CLOUD_DEPLOYMENT.md` |

---

## 3. Database Schema Extensions (SQLite & PostgreSQL Parity)

### 3.1 `sakhr-sci-fi-studio` Extensions
1. **`media_assets` (Media Library Metadata & Cloud Object Keys)**
   - `asset_id TEXT PRIMARY KEY`
   - `project_id TEXT` (nullable for standalone library uploads/imports)
   - `title TEXT NOT NULL`
   - `folder TEXT NOT NULL DEFAULT 'general'`
   - `tags_json JSONB / TEXT NOT NULL DEFAULT '[]'`
   - `media_type TEXT NOT NULL` (`video`, `image`, `audio`, `subtitle`, `document`)
   - `mime_type TEXT NOT NULL`
   - `storage_provider TEXT NOT NULL` (`s3`, `r2`, `local`)
   - `storage_key TEXT NOT NULL`
   - `size_bytes INTEGER NOT NULL DEFAULT 0`
   - `sha256_hash TEXT`
   - `metadata_json JSONB / TEXT NOT NULL DEFAULT '{}'`
   - `created_at TIMESTAMPTZ / TEXT NOT NULL`
   - `updated_at TIMESTAMPTZ / TEXT NOT NULL`
   - Indexes on `(folder, media_type)` and `created_at DESC`.

2. **`design_profiles` (Hybrid Design Studio Tokens)**
   - `profile_id TEXT PRIMARY KEY` (default `'default'`)
   - `name TEXT NOT NULL`
   - `theme_mode TEXT NOT NULL` (`command-midnight`, `studio-obsidian`, `youtube-cobalt`, `aurora-graph`)
   - `tokens_json JSONB / TEXT NOT NULL` (colors, surface opacity, glow intensity, radius, font scale, layout density)
   - `updated_by TEXT NOT NULL`
   - `updated_at TIMESTAMPTZ / TEXT NOT NULL`

3. **`research_items` (Discovered arXiv / RSS Intelligence)**
   - `item_id TEXT PRIMARY KEY`
   - `source TEXT NOT NULL` (`arxiv`, `rss`)
   - `external_id TEXT NOT NULL`
   - `title TEXT NOT NULL`
   - `summary TEXT NOT NULL`
   - `url TEXT NOT NULL`
   - `authors_json JSONB / TEXT NOT NULL DEFAULT '[]'`
   - `tags_json JSONB / TEXT NOT NULL DEFAULT '[]'`
   - `published_at TEXT`
   - `fetched_at TIMESTAMPTZ / TEXT NOT NULL`
   - Unique index on `(source, external_id)`.

4. **`workflow_definitions` & `workflow_runs` (Visual DAG Automation Studio)**
   - `workflow_definitions`: `workflow_id TEXT PRIMARY KEY`, `name TEXT NOT NULL`, `description TEXT NOT NULL`, `nodes_json JSONB / TEXT NOT NULL`, `edges_json JSONB / TEXT NOT NULL`, `created_at`, `updated_at`.
   - `workflow_runs`: `run_id TEXT PRIMARY KEY`, `workflow_id TEXT NOT NULL`, `status TEXT NOT NULL`, `trigger_source TEXT NOT NULL`, `events_json JSONB / TEXT NOT NULL`, `output_json JSONB / TEXT NOT NULL`, `started_at`, `finished_at`.

---

## 4. Cloud-First Deployment Topology

```
                     ┌──────────────────────────────────────┐
                     │     Next.js 14+ App Router (apps/web) │
                     │     Vercel / Cloudflare Pages         │
                     └──────────┬───────────────┬────────────┘
                                │ HTTPS + JWT   │ HTTPS + JWT
              ┌─────────────────▼───┐       ┌───▼─────────────────┐
              │ sakhr-sci-fi-studio │◄──────┤sakhr-youtube-manager│
              │ FastAPI (Render /   │ HTTP  │ FastAPI (Render /   │
              │ Cloud Run / HF)     │       │ Cloud Run / HF)     │
              └──┬──────────────┬───┘       └───┬─────────────────┘
                 │              │               │
       ┌─────────▼──────┐  ┌────▼─────────────┐ │
       │ Cloudflare R2  │  │ Neon / Supabase  │◄┘
       │ / AWS S3       │  │ PostgreSQL +     │
       │ (Presigned URL)│  │ pgvector (HNSW)  │
       └────────────────┘  └──────────────────┘
                 ▲
                 │ GPUWorkerPacket (async offload)
       ┌─────────┴────────────────────────────┐
       │ External GPU Worker (Colab / Kaggle) │
       │ Status: EXTERNAL_GPU_REQUIRED        │
       └──────────────────────────────────────┘
```

### Design Invariants
1. **Zero Termux / Phone Process Coupling**: Production Dockerfiles and runtime configs target standard Linux containers (`python:3.12-slim` + `ffmpeg`, `node:18-alpine` / Vercel).
2. **Honest Capability Reporting**: No simulated AI successes when keys are missing. Every feature resolves cleanly to `LIVE`, `CREDENTIALS_REQUIRED`, or `EXTERNAL_GPU_REQUIRED`.
3. **Service Boundary Preserved**: `sakhr-sci-fi-studio` and `sakhr-youtube-manager` remain independently deployable services communicating exclusively via versioned HTTP/JSON contracts.
4. **Zero Regressions**: All existing `/api/v1/*` routes, `/console` routes, and 47 baseline unit/integration tests remain intact.
