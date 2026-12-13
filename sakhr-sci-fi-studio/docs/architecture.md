# sakhr-sci-fi-studio Architecture (Milestone 1)

`sakhr-sci-fi-studio` is an independent FastAPI modular monolith responsible for transforming sci-fi prompts and production job requests into structured narrative blueprints, Scene Databases, and deterministic orchestrated workflows.

## Boundaries
- No direct Python imports from `sakhr-youtube-manager`. Integration happens solely via HTTP + versioned JSON Pydantic contracts.
- Heavy media generation (`video_lab`, `audio_lab`, `post_production`) is stubbed in Milestone 1 to respect the $0 local development constraint.
- All LLM providers implement `LLMProvider`, defaulting to `MockLLMProvider` when no external API key is configured.
