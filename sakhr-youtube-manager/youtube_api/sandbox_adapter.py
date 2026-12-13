"""Safe YouTube API boundary adapter (Milestone 1 & 2: live publishing disabled)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import JobState, new_id


class LivePublishingDisabledError(RuntimeError):
    """Raised whenever live public YouTube publishing is attempted."""


class YouTubeDraftPackage(BaseModel):
    """Validated local-only YouTube upload package (held in AWAITING_APPROVAL, never live)."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(default_factory=lambda: new_id("ytdraft"))
    title: str = Field(..., min_length=3, max_length=100)
    description: str = Field(..., min_length=10, max_length=5000)
    tags: list[str] = Field(default_factory=list)
    privacy_status: str = Field(default="private", pattern="^(private|unlisted)$")
    dry_run_only: bool = True
    bundle_job_id: str | None = None
    video_path: str | None = None
    subtitle_path: str | None = None
    thumbnail_path: str | None = None
    approval_state: JobState = JobState.AWAITING_APPROVAL


class YouTubeSandboxAdapter:
    """Safe sandbox adapter enforcing dry-run staging and AWAITING_APPROVAL holds."""

    def __init__(self, live_publish_enabled: bool = False) -> None:
        self.live_publish_enabled = live_publish_enabled
        self._staged_packages: dict[str, YouTubeDraftPackage] = {}

    def prepare_draft(self, package: YouTubeDraftPackage) -> dict[str, object]:
        if self.live_publish_enabled:
            raise LivePublishingDisabledError(
                "Live YouTube publishing is strictly disabled in Milestones 1 and 2."
            )
        return {
            "mode": "sandbox_dry_run",
            "published": False,
            "draft": package.model_dump(),
        }

    def stage_for_approval(self, package: YouTubeDraftPackage) -> dict[str, object]:
        """Hold assembled video + SRT + thumbnail artifacts in AWAITING_APPROVAL state."""
        if self.live_publish_enabled:
            raise LivePublishingDisabledError(
                "Live YouTube publishing is strictly disabled in Milestones 1 and 2."
            )
        package.approval_state = JobState.AWAITING_APPROVAL
        package.dry_run_only = True
        self._staged_packages[package.draft_id] = package
        return {
            "mode": "sandbox_staged",
            "published": False,
            "state": package.approval_state.value,
            "draft": package.model_dump(mode="json"),
        }

    def get_staged(self, draft_id: str) -> YouTubeDraftPackage | None:
        return self._staged_packages.get(draft_id)
