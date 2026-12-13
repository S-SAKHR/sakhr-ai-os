# Studio Integration Contracts (Version 1.0.0)

`sakhr-youtube-manager/core/contracts.py` mirrors the documented HTTP/JSON contract of `sakhr-sci-fi-studio`:
- `POST /api/v1/jobs` (`ProductionJobRequest` -> `ProductionJobStatus`)
- `GET /api/v1/jobs/{job_id}` (`ProductionJobStatus`)
- `POST /api/v1/jobs/{job_id}/approve` (`ApprovalDecision` -> `ProductionJobStatus`)
- `GET /api/v1/creative/projects/{project_id}/scene-db` (`SceneDatabase`)
