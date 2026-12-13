# SAKHR AI Creative Operating System — Cloud Deployment Guide

This guide deploys **SAKHR AI Creative Operating System** (`apps/web`, `sakhr-sci-fi-studio`, `sakhr-youtube-manager`) completely in the cloud using free-tier infrastructure (**zero Termux or local phone processes**).

---

## 1. Free-Tier Architecture & Explicit Limits

| Layer | Recommended Provider | Free-Tier Limits to Know |
|---|---|---|
| **Database (PostgreSQL + pgvector)** | **Neon** or **Supabase** | Neon Free: 0.5 GB storage, 191.9 compute hours/month, auto-suspend after 5 min idle (`pgvector` supported). Supabase Free: 500 MB DB, pauses after 7 days inactivity. |
| **Object Storage (S3/R2)** | **Cloudflare R2** | 10 GB/month storage, 1M Class A writes, 10M Class B reads, **$0 egress fees** (requires payment method on file for verification, stays $0 under limits). |
| **Backend APIs (FastAPI)** | **Render** (or Cloud Run / HF Spaces) | Render Free Web Service: 512 MB RAM, 0.1 CPU, spins down after 15 min idle (cold start ~30-50s). No persistent local disk across restarts — use Neon/Supabase + R2! |
| **Frontend (Next.js App Router)** | **Vercel** (or Cloudflare Pages) | Hobby Free: 100 GB bandwidth/mo, automatic HTTPS & preview deployments. |
| **Heavy GPU Diffusion (`Wan 2.2`, `FLUX.1`, `XTTS-v2`)** | **Google Colab / Kaggle** | Not hosted inside Render/Cloud Run CPU containers. Export `GPUWorkerPacket` JSON and execute on external T4/A100 notebooks (`EXTERNAL_GPU_REQUIRED`). |

---

## 2. Step-by-Step Deployment

### Step 1: Provision PostgreSQL + pgvector (Neon)
1. Create a free Neon project (`Postgres 16`).
2. Copy the pooled connection string (`postgresql://USER:PASSWORD@HOST/neondb?sslmode=require`).
3. Both services run idempotent `CREATE EXTENSION IF NOT EXISTS vector;` and table migrations automatically on startup when `STORAGE_BACKEND=postgres`.
4. (Recommended) Use separate databases or schemas (`sakhr_studio` and `sakhr_youtube`) for `STUDIO_POSTGRES_DSN` and `YM_POSTGRES_DSN`.

### Step 2: Provision Object Storage (Cloudflare R2)
1. In Cloudflare Dashboard -> **R2** -> Create bucket `sakhr-creative-media`.
2. Create an R2 API Token with **Object Read & Write** permissions on that bucket.
3. Configure CORS on the R2 bucket allowing `GET`, `PUT`, `HEAD` from your Vercel domain (`https://your-sakhr-web.vercel.app`).
4. Note your values:
   - `S3_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com`
   - `S3_BUCKET=sakhr-creative-media`
   - `S3_ACCESS_KEY_ID=<R2_ACCESS_KEY>`
   - `S3_SECRET_ACCESS_KEY=<R2_SECRET_KEY>`
   - `S3_REGION=auto`

### Step 3: Generate Production Secrets & Deploy Backends on Render (`infra/render.yaml`)
1. Generate cryptographically strong production values (stdout only — never commit secrets):
   ```bash
   python3 scripts/generate_prod_secrets.py --username operator
   ```
   Copy `JWT_SECRET`, `AUTH_BOOTSTRAP_SECRET`, `YM_TOKEN_VAULT_KEY`, and `OPERATOR_PASSWORD_HASH`.
2. Push the repository to GitHub (verify `.env` and `*.db` are **never** committed).
3. In Render Dashboard -> **New Blueprint** -> select `infra/render.yaml`.
4. Fill in the `sync: false` secrets:
   - `STUDIO_POSTGRES_DSN` & `YM_POSTGRES_DSN`
   - `S3_*` R2 variables
   - **Shared** `JWT_SECRET` (same >=32 char random string on both services so a single operator JWT & service-to-service bridge works across both APIs)
   - **Shared** `AUTH_BOOTSTRAP_SECRET` (for header-gated `X-Bootstrap-Secret` bootstrap in production)
   - **Shared** `OPERATOR_USERNAME` & `OPERATOR_PASSWORD_HASH` (PBKDF2-HMAC-SHA256 hash for `/api/v1/auth/login`)
   - `YM_TOKEN_VAULT_KEY` (valid 44-char Fernet key printed by `generate_prod_secrets.py`)
   - `YM_STUDIO_BASE_URL` (auto-wired via `fromService` or full `https://sakhr-sci-fi-studio.onrender.com` URL)
   - Optional free-tier AI keys: `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `HF_API_TOKEN`, `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `YM_YOUTUBE_CLIENT_ID`, `YM_YOUTUBE_CLIENT_SECRET`
5. Verify health & capabilities:
   - `GET https://<studio-host>/health`
   - `GET https://<studio-host>/api/v1/system/capabilities`
   - `GET https://<youtube-host>/api/v1/system/capabilities`

### Step 4: Deploy Frontend (`apps/web`) on Vercel
1. In Vercel -> **Add New Project** -> Import repo -> set **Root Directory** to `apps/web`.
2. Vercel auto-detects `apps/web/vercel.json` and Next.js 14.
3. Set Environment Variables in Vercel:
   - `NEXT_PUBLIC_STUDIO_API_URL=https://sakhr-sci-fi-studio.onrender.com`
   - `NEXT_PUBLIC_YOUTUBE_API_URL=https://sakhr-youtube-manager.onrender.com`
4. Deploy, then copy your live Vercel URL into `CORS_ALLOWED_ORIGINS` on both Render services.
5. Run automated live verification against your deployed HTTPS endpoints:
   ```bash
   python3 scripts/verify_live_deploy.py \
     --studio-url https://sakhr-sci-fi-studio.onrender.com \
     --youtube-url https://sakhr-youtube-manager.onrender.com \
     --web-url https://your-sakhr-web.vercel.app \
     --username operator \
     --password "<your-operator-password>"
   ```

---

## 3. Production Auth, AI Keys & Security Checklist
- Set `ENVIRONMENT=production` on both services (automatically enforces `SAKHR_REQUIRE_AUTH=true` and rejects weak/default `JWT_SECRET` values under 32 characters).
- Configure `JWT_SECRET` (>= 32 high-entropy characters, shared between `sakhr-sci-fi-studio` and `sakhr-youtube-manager`).
- Configure `OPERATOR_USERNAME` and `OPERATOR_PASSWORD_HASH` (generate a PBKDF2 hash locally with Python: `python3 -c 'from core.auth import hash_password; print(hash_password("your-strong-password"))'`) for `/api/v1/auth/login`.
- `POST /api/v1/auth/bootstrap` returns **HTTP 403** in production unless `X-Bootstrap-Secret` matches `AUTH_BOOTSTRAP_SECRET`.
- Optional free-tier AI provider keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `HF_API_TOKEN`) unlock live adapters in `AIProviderRegistry`; missing keys honestly report `CREDENTIALS_REQUIRED` or `EXTERNAL_GPU_REQUIRED`.
- Keep `YOUTUBE_LIVE_MODE=false` and `YM_YOUTUBE_LIVE_PUBLISH_ENABLED=false` until Google OAuth verification and quota approvals are complete.
- Rotate `YM_TOKEN_VAULT_KEY` via secure secret managers only.
