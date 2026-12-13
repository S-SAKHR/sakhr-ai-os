# SAKHR AI Creative Operating System

> **SCI-FI STUDIO × AI MANAGEMENT × CREATIVE INTELLIGENCE**  
> Cloud-first modular monorepo uniting autonomous sci-fi narrative & film production, YouTube strategy & publishing operations, resumable DAG agent orchestration, and a token-driven Next.js Web OS.

---

## Architecture Overview

| Service / App | Stack | Port | Purpose |
|---|---|---|---|
| `apps/web` | Next.js 14 App Router, TypeScript, Tailwind CSS | `3000` | Unified Web OS (`/command-center`, `/studio`, `/youtube`, `/agents`, `/research`, `/library`, `/design-studio`, `/settings`) |
| `sakhr-sci-fi-studio` | FastAPI, Pydantic v2, SQLite / PostgreSQL+pgvector, FFmpeg, S3/R2 | `8001` | Narrative pipeline, SceneDB, continuity bibles, FFmpeg bundle QA, `AIProviderRegistry`, Media Library, Design Studio, Research Discovery, Resumable Workflow IDE |
| `sakhr-youtube-manager` | FastAPI, Pydantic v2, Fernet `TokenVault`, SQLite / PostgreSQL+pgvector | `8002` | Channel-isolated YouTube OAuth ops, trend/strategy intelligence, approval-gated Studio bridge, analytics & cohort learning |
| `scripts/` | Python 3.12 CLI tools | — | Production secret generator (`generate_prod_secrets.py`), local prod E2E smoke (`e2e_local_prod_smoke.py`), live deploy verifier (`verify_live_deploy.py`) |
| `infra/` | Render Blueprint (`render.yaml`) + Dockerfiles | — | Zero-Termux container deployment definitions |

---

## Honest Capability Reporting

Every AI, storage, database, and GPU integration reports its true runtime state via `GET /api/v1/system/capabilities` and `GET /api/v1/system/providers`:
- `LIVE`: Credentials/binaries present and active.
- `CREDENTIALS_REQUIRED`: External API key, DB DSN, S3/R2 bucket, or OAuth secret missing.
- `EXTERNAL_GPU_REQUIRED`: Heavy diffusion/voice compute requires an external GPU worker (`GPUWorkerPacket` export for Colab/Kaggle).
- `DEV_MOCK`: Explicit offline deterministic mock adapter (never disguised as `LIVE`).

---

## Quick Local Development & Verification

```bash
# 1. Backend tests (offline-safe)
cd sakhr-sci-fi-studio && pytest -v
cd ../sakhr-youtube-manager && pytest -v

# 2. Frontend tests, typecheck, and production build
cd ../apps/web && npm run test && npm run typecheck && npm run build

# 3. Full production-mode E2E smoke across Studio (8001), YouTube Manager (8002), and Web OS (3000)
cd .. && python3 scripts/e2e_local_prod_smoke.py
```

---

## Documentation
- [SAKHR OS Architecture & Audit](docs/SAKHR_OS_ARCHITECTURE.md)
- [Cloud Deployment Guide (Free-Tier Neon + Cloudflare R2 + Render + Vercel)](docs/CLOUD_DEPLOYMENT.md)
