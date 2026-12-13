# Shared Contracts (Version 1.0.0)

Core Pydantic models exposed and accepted by `sakhr-sci-fi-studio`:
- `ProjectManifest`
- `CharacterSpec`
- `EnvironmentSpec`
- `SceneSpec`
- `ShotSpec`
- `ProductionJobRequest`
- `ProductionJobStatus`
- `ApprovalRequest`
- `ModelEntry`

All contracts enforce `extra="forbid"` and explicit schema versions so `sakhr-youtube-manager` and `sakhr-sci-fi-studio` evolve cleanly across documented HTTP boundaries.
