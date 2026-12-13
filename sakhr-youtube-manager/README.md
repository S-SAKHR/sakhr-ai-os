# sakhr-youtube-manager

FastAPI modular monolith for YouTube trend intelligence, content strategy, human-approval-gated production job submission, and safe YouTube API boundaries.

## Modules
- `core/`: Settings, structured logging, shared Pydantic contracts (versioned), and pluggable LLM provider.
- `agents/`: `TrendHunterAgent` and `ContentStrategistAgent`.
- `intelligence/`: Strategy pipeline turning topic briefs into approved production job requests.
- `production_client/`: Typed async and sync HTTP client targeting `sakhr-sci-fi-studio` with idempotency keys and human-approval gates.
- `youtube_api/`: Safe sandbox boundary stub (live public YouTube publishing is disabled in Milestone 1).
- `learning/`: Feedback/metrics boundary stub for future optimization loops.
- `memory/`: Local JSON repository for trend reports, strategy plans, and approval records.
- `api/`: FastAPI endpoints for strategy generation, approval management, and production job dispatch.
- `tests/`: Unit, client contract, and studio bridge integration tests.

## Running Tests
```bash
cd sakhr-youtube-manager
pytest
```
