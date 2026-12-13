# sakhr-youtube-manager Architecture (Milestone 1)

`sakhr-youtube-manager` is an independent FastAPI modular monolith handling trend intelligence, content strategy, human-approval gating, and dispatching production jobs to `sakhr-sci-fi-studio`.

## Boundaries
- Communicates with `sakhr-sci-fi-studio` exclusively through `ProductionClient` over HTTP using documented contract schemas.
- Enforces human approval gates (`ApprovalRequest`) before dispatching production jobs unless explicitly approved.
- Uses idempotency keys (`Idempotency-Key` header + `idempotency_key` payload field) on production job submissions.
- Live public YouTube publishing is disabled in Milestone 1 (`youtube_api/sandbox_adapter.py`).
