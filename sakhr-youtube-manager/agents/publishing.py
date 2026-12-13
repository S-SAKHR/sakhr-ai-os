"""PublishingAgent & ApprovalPolicyGate enforcing strict human sign-off and safety."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from agents.scheduling import SchedulingAgent
from agents.seo import SEOAgent
from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    ProductionBundleStatus,
    PublishingRecord,
    utc_now,
)
from memory.repository import ManagerRepository
from youtube_api.client import (
    UploadResult,
    YouTubeClientProtocol,
    YouTubeOperationForbiddenError,
)


class ApprovalPolicyError(PermissionError):
    """Raised when publishing violates ApprovalPolicyGate or safety rules."""


class ChannelIsolationError(PermissionError):
    """Raised when an operation attempts cross-channel access or mutation."""


class ApprovalPolicyGate:
    """Enforces verified, non-expired human ApprovalDecision before public/scheduled release."""

    def __init__(self, repository: ManagerRepository) -> None:
        self.repository = repository

    def require_valid_approval(
        self,
        *,
        record: PublishingRecord,
        expected_channel_id: str | None = None,
        allow_private_draft_without_approval: bool = True,
    ) -> ApprovalRequest | None:
        if expected_channel_id is not None and record.channel_id != expected_channel_id:
            raise ChannelIsolationError(
                f"Channel '{expected_channel_id}' cannot access PublishingRecord '{record.id}' owned by '{record.channel_id}'."
            )
        requires_gate = (
            record.privacy_status == "public"
            or record.scheduled_publish_at is not None
            or not allow_private_draft_without_approval
        )
        if not requires_gate:
            return None

        if not record.approval_id:
            raise ApprovalPolicyError(
                "Public or scheduled YouTube release requires a verified ApprovalRequest in SQLite."
            )

        approval = self.repository.get_approval(record.approval_id)
        if approval is None:
            raise ApprovalPolicyError(
                f"Approval '{record.approval_id}' not found in SQLite."
            )
        if approval.job_id != record.id:
            raise ChannelIsolationError(
                f"Approval '{approval.approval_id}' is bound to '{approval.job_id}', not '{record.id}'."
            )
        if approval.status != ApprovalStatus.APPROVED:
            raise ApprovalPolicyError(
                f"Approval '{record.approval_id}' is '{approval.status.value}', not APPROVED."
            )
        if not approval.reviewer or approval.reviewer in {"anonymous", "bot", "auto"}:
            raise ApprovalPolicyError(
                "Approval gate requires a verified human reviewer."
            )
        if approval.expires_at is not None:
            exp = (
                approval.expires_at
                if approval.expires_at.tzinfo is not None
                else approval.expires_at.replace(tzinfo=timezone.utc)
            )
            if utc_now() > exp:
                raise ApprovalPolicyError(
                    f"Approval '{record.approval_id}' expired at {exp.isoformat()}."
                )
        return approval


class PublishingAgent:
    """Prepares SEO/scheduling, enforces ApprovalPolicyGate, uploads via YouTube client."""

    name = "PublishingAgent"

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        youtube_client: YouTubeClientProtocol,
        seo_agent: SEOAgent | None = None,
        scheduling_agent: SchedulingAgent | None = None,
        approval_ttl_hours: int = 24,
    ) -> None:
        self.repository = repository
        self.youtube_client = youtube_client
        self.seo_agent = seo_agent or SEOAgent()
        self.scheduling_agent = scheduling_agent or SchedulingAgent(repository=repository)
        self.policy_gate = ApprovalPolicyGate(repository=repository)
        self.approval_ttl_hours = approval_ttl_hours

    def prepare_publish(
        self,
        *,
        channel_id: str,
        bundle: ProductionBundleStatus,
        strategy: ContentStrategyBrief,
        scene_database: dict | None = None,
        desired_privacy: str = "private",
        schedule_publish: bool = False,
        requested_publish_at: datetime | None = None,
    ) -> tuple[PublishingRecord, ApprovalRequest]:
        """Generate SEO + optional schedule slot and hold record in AWAITING_APPROVAL."""
        channel = self.repository.get_channel(channel_id)
        if channel is None:
            raise KeyError(f"Channel '{channel_id}' is not connected.")

        seo = self.seo_agent.generate(strategy=strategy, scene_database=scene_database)
        scheduled_at: datetime | None = None
        privacy = desired_privacy

        if schedule_publish or requested_publish_at is not None:
            slot = self.scheduling_agent.allocate_slot(
                channel_id,
                requested_publish_at=requested_publish_at,
            )
            scheduled_at = slot.scheduled_publish_at
            privacy = slot.privacy_status  # Always 'private' when publishAt is set

        record = PublishingRecord(
            channel_id=channel_id,
            bundle_id=bundle.bundle_job_id,
            title=seo.title,
            description=seo.description,
            tags=seo.tags,
            privacy_status=privacy,
            scheduled_publish_at=scheduled_at,
            status="AWAITING_APPROVAL",
        )
        approval = ApprovalRequest(
            job_id=record.id,
            stage="youtube_publish_release",
            requested_action=(
                f"Upload '{record.title}' to channel {channel_id} "
                f"(privacy={privacy}, scheduled={scheduled_at.isoformat() if scheduled_at else 'none'})"
            ),
            reason="Human approval required before uploading/scheduling/publishing to YouTube.",
            requested_by="PublishingAgent",
            expires_at=utc_now() + timedelta(hours=self.approval_ttl_hours),
        )
        record.approval_id = approval.approval_id
        self.repository.save_approval(approval)
        self.repository.save_publishing_record(record)
        return record, approval

    def record_approval(
        self,
        approval_id: str,
        decision: ApprovalDecision,
        *,
        expires_at: datetime | None = None,
        channel_id: str | None = None,
    ) -> ApprovalRequest:
        """Persist human approval/rejection decision for a publishing record."""
        approval = self.repository.get_approval(approval_id)
        if approval is None:
            raise KeyError(f"Approval '{approval_id}' not found.")
        record = self.repository.get_publishing_record(approval.job_id)
        if channel_id is not None:
            if record is None or record.channel_id != channel_id:
                raise ChannelIsolationError(
                    f"Channel '{channel_id}' is not authorized to approve '{approval_id}'."
                )

        approval.reviewer = decision.reviewer
        approval.decision_notes = decision.decision_notes
        approval.decided_at = utc_now()
        approval.status = ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED
        if expires_at is not None:
            approval.expires_at = expires_at
        self.repository.save_approval(approval)

        if record is not None and not decision.approved:
            record.status = "REJECTED"
            self.repository.save_publishing_record(record)
        return approval

    async def execute_publish(
        self,
        *,
        record_id: str,
        video_path: Path | str,
        channel_id: str | None = None,
        allow_private_draft_without_approval: bool = False,
    ) -> tuple[PublishingRecord, UploadResult]:
        """Enforce ApprovalPolicyGate and execute resumable upload via YouTubeClientProtocol."""
        record = self.repository.get_publishing_record(record_id)
        if record is None:
            raise KeyError(f"PublishingRecord '{record_id}' not found.")

        self.policy_gate.require_valid_approval(
            record=record,
            expected_channel_id=channel_id,
            allow_private_draft_without_approval=allow_private_draft_without_approval,
        )

        upload = await self.youtube_client.resumable_upload_video(
            channel_id=record.channel_id,
            video_path=video_path,
            title=record.title,
            description=record.description,
            tags=record.tags,
            privacy_status=record.privacy_status,
            publish_at=record.scheduled_publish_at,
        )
        record.youtube_video_id = upload.youtube_video_id
        record.status = "SCHEDULED" if record.scheduled_publish_at else f"UPLOADED_{record.privacy_status.upper()}"
        self.repository.save_publishing_record(record)
        return record, upload

    async def delete_video(self, channel_id: str, youtube_video_id: str) -> None:
        """Unconditionally blocked safety guard."""
        raise YouTubeOperationForbiddenError(
            "PublishingAgent is strictly prohibited from deleting YouTube videos."
        )
