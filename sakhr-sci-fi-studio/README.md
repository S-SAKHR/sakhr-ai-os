# sakhr-sci-fi-studio

FastAPI modular monolith for AI-assisted sci-fi story engineering, screenplay synthesis, storyboarding, Scene Database persistence, and deterministic production orchestration.

## Modules
- `core/`: Settings, structured logging, typed Pydantic contracts, explicit model registry, pluggable LLM provider, and deterministic orchestrator.
- `agents/`: `ResearchAgent`, `StoryArchitectAgent`, `ScreenplayWriterAgent`, `StoryboardAgent`.
- `creative_studio/`: End-to-end Milestone 1 blueprint and Scene Database pipeline.
- `video_lab/`, `audio_lab/`, `post_production/`: Boundary contract stubs (no heavy GPU diffusion in Milestone 1).
- `memory/`: JSON-backed repository for Scene Databases, production jobs, and approval records.
- `api/`: FastAPI application exposing health, creative blueprint, job, approval, and model registry endpoints.
- `workers/`: Lightweight job execution runner.
- `tests/`: Unit and API tests.

## Running Tests
```bash
cd sakhr-sci-fi-studio
pytest
```
