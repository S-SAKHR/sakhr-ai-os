"""SchedulingAgent: computes conflict-free UTC publish slots enforcing YouTube rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict

from core.contracts import utc_now
from memory.repository import ManagerRepository


class ScheduleSlot(BaseModel):
    """Conflict-free YouTube publish slot."""

    model_config = ConfigDict(extra="forbid")

    scheduled_publish_at: datetime
    privacy_status: str = "private"  # YouTube requires 'private' when publishAt is set


class SchedulingAgent:
    """Assigns conflict-free publishAt slots and enforces YouTube private-until-publishAt rule."""

    name = "SchedulingAgent"

    def __init__(
        self,
        repository: ManagerRepository,
        min_spacing_hours: int = 24,
        preferred_utc_hour: int = 16,
    ) -> None:
        self.repository = repository
        self.min_spacing_hours = min_spacing_hours
        self.preferred_utc_hour = preferred_utc_hour

    def allocate_slot(
        self,
        channel_id: str,
        *,
        requested_publish_at: datetime | None = None,
    ) -> ScheduleSlot:
        """Compute a future conflict-free UTC publish slot with privacy_status='private'."""
        now = utc_now()
        existing = self.repository.list_publishing_records(channel_id)
        taken_times = [
            r.scheduled_publish_at
            if r.scheduled_publish_at.tzinfo is not None
            else r.scheduled_publish_at.replace(tzinfo=timezone.utc)
            for r in existing
            if r.scheduled_publish_at is not None
        ]

        if requested_publish_at is not None:
            candidate = (
                requested_publish_at
                if requested_publish_at.tzinfo is not None
                else requested_publish_at.replace(tzinfo=timezone.utc)
            )
            if candidate <= now:
                raise ValueError("scheduled_publish_at must be in the future.")
        else:
            tomorrow = (now + timedelta(days=1)).replace(
                hour=self.preferred_utc_hour,
                minute=0,
                second=0,
                microsecond=0,
            )
            candidate = tomorrow

        spacing = timedelta(hours=self.min_spacing_hours)
        while any(abs(candidate - t) < spacing for t in taken_times):
            candidate = candidate + spacing

        return ScheduleSlot(
            scheduled_publish_at=candidate,
            privacy_status="private",
        )
